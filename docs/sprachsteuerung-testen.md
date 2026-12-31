# Sprachsteuerung testen

Schritt-für-Schritt-Anleitung für den ersten Praxistest von
„yo bot, spiel mal …". Technischer Hintergrund →
[ADR 0011](adr/0011-sprachsteuerung-ein-parser-zwei-eingaenge.md).

**Stand 23.12.2026:** Eigenes Zuhören läuft live (Empfang, Weckwort, `!p`). Noch nicht
durchgeklickt ist die Weiche zum DM-Bot (Teil 2). „yo bot" steht hier für das eigene
Weckwort aus `VOICE_WAKE_WORDS`.

---

## Vorbereitung

Die `.env` ist bereits vorbereitet:

```
VOICE_CONTROL=true
VOICE_OWN_LISTEN=true
DM_BOT_USER_ID=          ← wird in Teil 2 gefüllt
```

- [ ] Bot **neu starten** (`start.bat`) — ein laufender Bot hat noch den alten Code
- [ ] Im Terminal steht `[DMBridge] /command aktiv – Sprachbefehle vom DM-Bot.`

Fehlt diese Zeile, greift `VOICE_CONTROL=true` nicht. Dann `.env` prüfen.

---

## Teil 1 — Ohne Mikrofon: funktioniert die Kette?

Das prüft Parser, Rechte und Command-Ausführung, bevor Audio ins Spiel kommt.

- [ ] `!j` — Bot kommt in deinen Voice-Channel
- [ ] Der Bot hört von selbst zu (`VOICE_AUTO_LISTEN`): im Terminal `[Voice-Listen] Aktiviert`,
      `!listen` zeigt „Mithören: an". Sonst `!listen on`
- [ ] Deine Discord-ID holen: Rechtsklick auf dich selbst → **ID kopieren**
      (Entwicklermodus muss in den Discord-Einstellungen an sein)
- [ ] In einem Terminal (Git Bash), `DEINE_ID` ersetzen:

```bash
curl -X POST http://127.0.0.1:8765/command \
  -H "Content-Type: application/json" \
  -d '{"text":"yo bot spiel mal Bohemian Rhapsody","user_id":"DEINE_ID"}'
```

**Erwartet:** Antwort `{"status":"executed","command":"p","arg":"Bohemian Rhapsody"}`,
im Chat „🎙️ Verstanden", der Song startet, im Terminal eine
`[Sprachbefehl] (bridge)`-Zeile.

Weitere Sätze zum Durchprobieren (jeweils `text` austauschen):

| Satz | Erwartet |
|---|---|
| `yo bot überspring das mal` | überspringt (`!s`) |
| `yo bot mach mal die Musik aus` | stoppt (`!stop`) |
| `yo bot was läuft als nächstes` | zeigt die Queue |
| `yo bot mach mal mehr Bass rein` | schaltet EQ auf `bassboost` |
| `wie war eigentlich dein Tag` | **nichts** — `{"status":"ignored","reason":"no_wake_word"}` |
| `yo bot blablubb` | Rückfrage im Chat, kein Command |

- [ ] Der Satz ohne Weckwort postet **nichts** in den Chat (nur `bot.log` bekommt eine `[STT]`-Zeile, ohne den Wortlaut)

---

## Teil 2 — Die Weiche: DM-Bot erkennen

Ziel: sitzt der DM-Bot im Channel, lädt der Musikbot **kein eigenes Modell**.

- [ ] DM-Bot in denselben Voice-Channel holen
- [ ] `!listen off`, dann `!listen on`
- [ ] Der Musikbot schreibt dir jetzt eine Zeile wie:
      *„💡 **DungeonMaster** ist auch im Channel. Wenn das dein DM-Bot ist, trag
      `DM_BOT_USER_ID=123456789` in die .env ein …"*
- [ ] Diese ID in die `.env` bei `DM_BOT_USER_ID=` eintragen
- [ ] Bot neu starten

Ab jetzt gilt die Weiche. Prüfen:

- [ ] Mit DM-Bot im Channel: `!listen on` → meldet „über DM-Bot", **kein**
      „Sprachmodell bereit" im Log, `nvidia-smi` zeigt **keinen** zusätzlichen Speicher
- [ ] DM-Bot verlässt den Channel → nach ~10 Sekunden die Meldung über den Quellenwechsel,
      danach hört der Musikbot selbst zu
- [ ] DM-Bot kommt zurück → **sofort** Meldung über den Quellenwechsel,
      `nvidia-smi` zeigt die ~2,5 GB wieder frei

---

## Teil 3 — Mit Mikrofon: hört er wirklich zu?

Voraussetzung: DM-Bot ist **nicht** im Channel (sonst hört der Musikbot
absichtlich nicht selbst).

- [ ] `!j`, dann `!listen on` → nach ein paar
      Sekunden die Bereitschaftsmeldung
- [ ] `nvidia-smi` zeigt ~2,5 GB mehr belegt
- [ ] **Sprich:** „yo bot, spiel mal Bohemian Rhapsody"
      → Bestätigung im Chat, Song startet
- [ ] **Sprich:** „yo bot, überspring das mal" → springt weiter
- [ ] **Sprich normal weiter, ohne „yo bot"** → im Chat passiert **nichts**
- [ ] `!listen off` → Zuhören endet, Modell wird freigegeben

### Der wichtigste Regressionstest

- [ ] Song läuft, `!s` drücken → danach **noch einmal sprechen**.
      Der Bot muss weiterhin reagieren.

Hintergrund: bei aktivem Empfang beendet ein rohes `vc.stop()` auch das
Zuhören. Das ist entschärft, aber genau hier würde es auffallen — und zwar nur
hier.

---

## Wenn etwas nicht klappt

Zuerst immer `bot.log` ansehen (bekommt **immer** die volle Diagnose,
unabhängig vom Terminal-Modus). Alternativ `!debug on` für mehr im Terminal.

| Symptom | Wahrscheinliche Ursache |
|---|---|
| Keine `[DMBridge] /command aktiv`-Zeile beim Start | `VOICE_CONTROL` nicht `true`, oder Bot nicht neu gestartet |
| `curl` antwortet `{"reason":"disabled"}` | Zuhören ist aus: Bot in keinem Channel oder von Hand ausgeschaltet → `!listen on` |
| `curl` antwortet `{"reason":"unknown_user"}` | falsche User-ID |
| `curl` antwortet `{"reason":"dm_speaking"}` | der DM-Bot spricht gerade — kurz warten |
| Bot reagiert auf Sprache gar nicht, **`[STT]`-Zeilen im Log vorhanden** | Audio kommt an, nur das Weckwort wird nicht erkannt → `!debug on`, noch einmal sprechen: dann steht im Log, was Whisper stattdessen verstanden hat (sonst ohne Wortlaut) |
| `[STT] Verworfen: nur das Weckwort` im Log | Whisper hat bloß seinen Hinweistext zurückgegeben, oder du hast nur das Weckwort gesagt → Befehl im selben Satz sprechen |
| Warnung `[STT] Empfangene Sprache nicht lesbar` | Die Entschlüsselung (DAVE) klappt nicht → der Grund steht in der Zeile; `davey`-Version in der venv prüfen ([ADR 0015](adr/0015-davey-unter-0-2-gepinnt.md)) |
| Bot reagiert nicht, **keine `[STT]`-Zeilen** | es kommt kein Audio an → das ist der Punkt, an dem `discord-ext-voice-recv` das Problem wäre |
| „Sprachmodell konnte nicht geladen werden" | GPU/CUDA-Problem. Notfalls `VOICE_STT_ALLOW_CPU=true` (kostet dann CPU-Leistung beim Spielen) |
| Er schneidet dich mitten im Satz ab | `VOICE_SILENCE_MS` erhöhen (Default 800) |
| Er wartet nach dem Sprechen zu lange | `VOICE_SILENCE_MS` senken |
| Leise gesprochene Sätze werden geschluckt | Rauschgate liegt bei −50 dBFS; normale Sprache lag im Test bei −24. Im Log steht „Segment verworfen (zu leise, … dBFS)" |
| Kurze Wörter werden ignoriert | `VOICE_MIN_MS` senken (Default 700) |

---

## Was danach offen bleibt

- **Empfehlungen** („spiel was Chilliges") führen bewusst noch zur Rückfrage.
  Das ist ein eigenes Thema und war ausdrücklich zurückgestellt.
- **Der DM-Bot kann noch nichts schicken.** Damit gesprochene Wünsche *über
  ihn* laufen (statt über das eigene Modell), muss in seinem Repo bei „yo bot"
  im Transkript ein `POST /command` mit `Content-Type: application/json` abgesetzt werden — Payload und Auth stehen
  in `cogs/dm_bridge.py` (`_handle_command`, `_secret_ok`). Solange
  das fehlt, hört der Musikbot immer selbst zu, wenn er allein im Channel ist.
- **Weckwörter müssen in beiden Repos gleich sein**, sobald der DM-Bot Sätze schickt.
  Ändere `VOICE_WAKE_WORDS` dann nie nur auf einer Seite, sonst reagiert der Bot einfach nicht mehr.
