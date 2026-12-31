# Sprachsteuerung

[← Architektur-Übersicht](../architecture.md)

## Sprachsteuerung ("yo bot, spiel mal ...")

Details und Begründungen → [ADR 0011](../adr/0011-sprachsteuerung-ein-parser-zwei-eingaenge.md).

**Ein Parser, zwei Eingänge.** `VoiceListen.handle_text()` (`cogs/voice_listen.py`)
ist die einzige Stelle, durch die ein gesprochener Satz läuft:

```
DM-Bot im Voice-Channel? ──ja──▶  DM-Bot transkribiert ohnehin
                                  └─▶ POST /command ──┐
                                                      ├──▶ handle_text() ──▶ !p / !s / !x / ...
   ──nein──▶  eigenes Zuhören (voice-recv + Whisper)  ──┘
```

Sitzt der DM-Bot im Channel, hört dieser Bot **nicht** selbst zu: er transkribiert
bereits mit `faster-whisper-medium`, ein zweites Modell daneben wäre doppelte
Arbeit und doppelter VRAM. Erkannt wird er über die konfigurierte
`DM_BOT_USER_ID`, nie per Heuristik.

**Parser** (`utils/nl_parser.py`, rein und ohne Discord-Import): Weckwort-Regex
(tolerant gegenüber Whispers Schreibweisen — "Yo, Bot!", "Jo Bott.", "Yobot"),
dann eine Intent-Tabelle von spezifisch nach generisch. Die Songsuche steht als
Catch-all ganz unten, weil fast jeder Steuersatz ebenfalls ein Spiel-Verb
enthält ("mach mal aus", "spiel weiter"). Steuerwörter in Titeln („spiel Don't Stop
Me Now") erkennt `_is_song_title()`: beginnt der Satz mit „spiel" und bleibt neben dem
Treffer mehr als Füllwörter übrig, ist es eine Songsuche. Die Rückgabe ist ein Tupel
`(weckwort_gefunden, intent)` — ohne Weckwort schweigt der Bot, mit Weckwort
aber ohne Intent stellt er eine Rückfrage.

**Ausführung:** synthetische Message nach dem Muster aus `views/help_view.py`
(Referenz-Nachricht kopieren, Autor auf den Sprecher, Inhalt auf den Befehl,
dann `bot.get_context` + `bot.invoke`). Damit laufen alle bestehenden Checks
mit — Sprache ist kein zweiter, laxerer Weg in den Bot hinein.

**Flags:** `VOICE_CONTROL` (Master, Default aus — ohne ihn existiert
`/command` gar nicht), `VOICE_OWN_LISTEN` (eigenes Zuhören, braucht Neustart),
`DM_BOT_USER_ID`, `VOICE_WAKE_WORDS`, `VOICE_BLOCKED_USER_IDS`; fürs eigene
Zuhören außerdem `VOICE_STT_MODEL`/`_DEVICE`/`_COMPUTE`/`_ALLOW_CPU`
(Default `medium`/`cuda`/`float16`/`false`) und `VOICE_SILENCE_MS`/`_MIN_MS`/`_MAX_MS`
(800/700/12000). Ohne `VOICE_AUTO_LISTEN` muss `!listen on` zur Laufzeit geschaltet werden
(`check_admin`, siehe `ADMIN_ROLE_ID`); die Nachricht dient als Referenz für
die Command-Ausführung.

**🎙️-Knopf:** Derselbe Schalter sitzt auf der Now-Playing-Karte (eigene Reihe, nur mit
`VOICE_CONTROL`) und an der Antwort auf `!listen` ohne Argument (`views/listen_view.py`,
persistent, überlebt Neustarts). Grün = hört zu. Beide laufen über `VoiceListen.toggle()`
→ `turn_on()`/`turn_off()`, wie `!listen on|off`. Ein Klick tut immer, was der Knopf
zeigt, auch wenn er veraltet ist. Verlässt der Bot den Channel (`!l`, Auto-Leave),
schaltet sich das eigene Zuhören aus.

**Von selbst an** (`VOICE_AUTO_LISTEN`, Default an, wirkt nur mit `VOICE_CONTROL`): Betritt der
Bot einen Channel, schaltet `_auto_einschalten()` das Zuhören stumm ein (der Knopf ist grün). Referenz
und Antwortkanal liefert der letzte Befehl (`on_command`), meist das `!j`/`!p`, das den Bot geholt
hat. Ist der Bot ohne Befehl beigetreten (`AUTO_JOIN_OWNER`), holt der erste getippte Befehl das
Einschalten nach. Von Hand ausgeschaltet (`!listen off`, Knopf) bleibt es bis zum nächsten Bot-Start aus.

**Eigenes Zuhören** (`VOICE_OWN_LISTEN=true`, Neustart nötig): `SpeechSink`
(`cogs/voice_sink.py`) nimmt die Pakete roh an (`wants_opus()` = True), löst die
Ende-zu-Ende-Verschlüsselung (DAVE) über die `dave_session` von discord.py und
dekodiert selbst — `voice_recv` kennt DAVE nicht und bräche beim ersten
unlesbaren Paket den ganzen Empfang ab. Unlesbare Pakete werden übersprungen,
nach 100 in Folge kommt einmal eine `[STT]`-Warnung. Das PCM landet pro Sprecher in
`SpeakerBuffers` (`utils/speech_buffer.py`). Ein Segment gilt als fertig,
wenn `VOICE_SILENCE_MS` (800 ms) kein Paket mehr kam — bewusst über die Paketlücke statt über die
`speaking`-Events, die Clients unzuverlässig setzen. `_flush_loop` (200 ms)
holt fertige Segmente ab. In Sprechpausen schickt Discord nichts; der Puffer trägt
die Lücke als Stille nach, sonst klebten die Wörter aneinander. Ein Rauschgate bei
−50 dBFS (lautester 300-ms-Abschnitt) spart die GPU bei bloßem Geräusch,
`utils/pcm.py` rechnet 48 kHz Stereo auf 16 kHz Mono float32 um (Tiefpass, dann
jedes dritte Sample, nur numpy), und `utils/stt.py` transkribiert in
`asyncio.to_thread`. Als Schreibhilfe bekommt Whisper das Weckwort mit (`STT_PROMPT`) —
nur das Weckwort, nie einen ganzen Befehl: auf unklarem Ton gibt es den Hinweis selbst
zurück, und „Ananas, spiel mal ein Lied." startete so Songs, die niemand wollte. Besteht
das Transkript nur aus dem Hinweis, auch mehrfach, verwirft es `stt.ist_prompt_echo()` still;
ein allein gesprochenes Weckwort bleibt deshalb ohne Antwort. Baut der Music-Cog die Sprachverbindung neu auf
([Voice-Reparatur](voice-connection.md)), hängt `on_voice_rebuilt` den
Empfänger an den neuen Client.

**Die Weiche:** Betritt der DM-Bot den Channel, wird sofort abgeschaltet und
das Modell aus dem VRAM freigegeben. Geht er, wird erst nach 10 s Karenz
wieder geladen — asymmetrisch, weil Abschalten gratis ist und Anschalten
~20 s Ladezeit und 2,5 GB VRAM kostet.

**Logging:** `[Sprachbefehl]` (essential, mit Quellen-Präfix `(bridge)`/`(eigen)`)
für alles mit Weckwort, `[STT]` (quiet) für Sätze ohne Weckwort — dort ohne
Wortlaut, damit Gespräche aus dem Channel nicht in `bot.log` landen. Nur bei
`!debug on` steht der Text dabei (Fehlersuche am Weckwort).
