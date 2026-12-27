# Smoke-Checkliste (manuell, End-to-End)

Nach jedem substanziellen Prompt/Refactoring manuell durchgehen — die Tests decken Playback/Voice nicht ab. Headless-Variante: A/B-Worktree-Diff (`.env` in den Worktree mitkopieren!).

## Grundfunktionen

- [ ] `!j` → Bot joint den Voice-Channel; `!l` → verlässt ihn
- [ ] `!p <Suchbegriff>` → erster Treffer spielt sofort, Alternativen erscheinen als Buttons (`SearchAutoplayView`, 30 s Timeout)
- [ ] Klick auf einen Alternativen-Button → Alternative spielt
- [ ] `!p <URL>` → Track wird eingereiht; erneutes `!p` derselben URL → Duplikat-Warnung
- [ ] `!p <Playlist-URL>` → mehrere Einträge landen in der Queue
- [ ] Songwechsel → die Karte des vorherigen Songs wird zur Zeile `🎶 Titel` (keine Karte, keine Buttons mehr); **genau eine** Karte im Channel, die des laufenden Songs
- [ ] Karte (Components V2): Titel als Link – auch bei Titeln mit Emojis, `|`, `[ ]` oder `*` (kein roher `[…](<url>)`-Text; Emojis fehlen im Titel), Fortschrittsbalken läuft mit, bei YouTube das Thumbnail als Bild zwischen Balken und Details (kompakt, nicht kartenfüllend), sonst klein rechts, grauer Button mit rotem ❌ **oben rechts**
- [ ] Kein 🔗-Button mehr; Kartentitel bleibt ein Link. Nicht-YouTube mit kleinem Vorschaubild: Bild bleibt rechts neben den Details, ⭐ in eigener Reihe über den Steuer-Buttons; Radio-Karte ohne ⭐
- [ ] ❌ klicken → Queue leer, Wiedergabe stoppt, „geleert"-Meldung im Channel (wie `!clear`)
- [ ] `REQUIRE_SAME_VOICE=true`: jeder Button der Karte (Zurück, Pause, Skip, Autoplay, Loop, ❌, ⭐) sowie `!x`/`!resume`/`!loop`/`!replay` von außerhalb des Voice-Channels → nur Absage, nichts ändert sich; Owner kommt immer durch
- [ ] `REQUIRE_SAME_VOICE=true`, zweiter Account in einem **anderen** Voice-Channel, Musik läuft: `!radio 1`, `!l` und `!j` → nur Absage, Musik läuft weiter, Bot bleibt; Klick auf einen Alternativ-Button nach `!p <Suche>` → Absage nur für den Klickenden sichtbar, Song läuft weiter
- [ ] `REQUIRE_SAME_VOICE=true`, Radio läuft: `!p <Suche>` / `!next <Suche>` von außerhalb → Absage, Sender läuft weiter; läuft ein Song statt Radio, reihen beide von außerhalb weiterhin ein
- [ ] `REQUIRE_SAME_VOICE=true`: dieselben Befehle aus dem Channel des Bots und vom Owner von überall → funktionieren; `!radio` (Liste) von außerhalb → Liste erscheint
- [ ] `REQUIRE_SAME_VOICE=true`: alle verlassen den Channel des Bots → `!j` aus einem anderen Channel holt ihn herüber; Bot in keinem Channel → `!j` und `!radio 1` holen ihn wie gewohnt
- [ ] `REQUIRE_SAME_VOICE=true` + `!listen on`: „yo bot, hau ab“ bzw. „yo bot, komm mal rein“ aus dem Channel des Bots funktionieren (auch über den DM-Bot); `/speak` der DM-Bridge spielt unverändert
- [ ] `REQUIRE_SAME_VOICE=false` (Default): `!radio`, `!j`, `!l` und die Alternativ-Buttons funktionieren von überall wie bisher
- [ ] Auch nach Queue-Ende + neuem `!p` und nach `!radio` (Übernahme von Musik) bleibt keine alte Karte mit Buttons stehen
- [ ] `!clear` und ❌ (auch bei Radio und bei pausiertem Song): Karte wird **sofort** zur Textzeile `🎶 Titel`
- [ ] Queue-Ende (Autoplay aus): Karte bleibt samt Buttons stehen, Balken auf 100 %; nächster `!p` → alte Karte wird Textzeile
- [ ] `!s` bzw. ⏭ mit weiterem Song in der Queue: Karte des übersprungenen Songs verschwindet ganz (keine Textzeile), keine „Übersprungen“-Meldung
- [ ] ⏭ auf den letzten Song (Autoplay aus): Karte bleibt stehen, verschwindet erst beim nächsten Song
- [ ] `!q` → paginierte Queue (Prev/Next-Buttons); Footer-Dauersumme, fehlende Dauern als `≥ Summe (n ohne Angabe)`
- [ ] Skip-Button funktioniert; Pause/Fortsetzen ist **ein** Button, der Beschriftung und Farbe wechselt (blau ↔ grün); Pause/Fortsetzen, Autoplay und Loop schreiben **nichts** in den Chat und zeigen kein „Interaktion fehlgeschlagen"
- [ ] Zurück-Button rot; Autoplay-Button rot = an, Loop-Button grün = an, beide grau = aus; auch nach `!loop`/`!x` per Befehl zieht die Karte binnen ~5 s nach
- [ ] ⏮ Zurück → vorheriger Song spielt, der eben laufende steht als Nächstes in der Queue; aus der Pause heraus startet genau **ein** Song
- [ ] ⏮ mehrmals hintereinander → geht jedes Mal einen Song weiter zurück (A, B, C gespielt: ⏮ → B, ⏮ → A)
- [ ] ⭐ sitzt rechts neben der Dauer-Zeile (keine Uploader-Zeile auf der Karte); nicht gespeichert = leerer ☆, Klick → gelber ⭐, nochmal → ☆; Button bleibt grau, ohne Chat-Meldung; `!favs` zeigt die Liste, `!favs play` reiht ein, `!favs remove 1`, `!fav` per Befehl; nach Neustart ist die Liste noch da
- [ ] Karte zeigt „Als Nächstes" mit dem ersten Queue-Titel; ändert sich nach `!p`/`!remove` binnen ~5 s
- [ ] Nach ❌ oder `!clear`: Geleert-Meldung hat 30 s einen Rückgängig-Button → Song und Queue sind zurück, Wiedergabe startet wieder; nach 30 s verschwindet der Button
- [ ] `!q` → Song im Auswahlmenü wählen → „Entfernen" bzw. „Als Nächstes" wirkt auf den richtigen Song, Liste lädt neu; nach 60 s verschwinden die Bedienelemente
- [ ] `!eq <preset>` mid-song → aktueller Track startet mit neuem Filter neu
- [ ] `!score` → Top 10 absteigend; Titel mit `*`, `_`, `||`, Backticks oder `[Text](url)` stehen als Klartext in Fettschrift (keine Spoiler, keine Links); `!seek` und `!eq` mitten im Song erhöhen den Zähler des laufenden Songs nicht
- [ ] `!next <Suche/URL>` → Track landet vorn in der Queue
- [ ] `!now <n>` → Queue-Eintrag an Position n rückt nach vorn + aktueller Song wird geskippt
- [ ] Fortschrittsbalken aktualisiert im **5-Sekunden-Takt** (21 Schritte, Endsprung ans Songende); kein 429-Fallback im Log
- [ ] Skip/`!stop` in den ersten 2 s eines Tracks → **keine** gelbe FFmpeg-stderr-Warnung im Terminal (nur echte Fehler warnen)

## Übergänge & Prefetch

- [ ] Während Song N läuft: Queue-Songs N+1/N+2 werden wirklich vorgeladen (`[Prefetch] Lade vor` nach spätestens ~15 s Startphase) → Übergang ohne hörbare Lücke
- [ ] `!shuffle`/`!move`/`!remove` mid-song → Prefetch zielt auf die **neue** Reihenfolge (Log zeigt neuen Titel), Übergang bleibt nahtlos
- [ ] `!x` (Pause) → `!resume` → Song zu Ende hören: Autoplay feuert am Songende, Balken finalisiert, Watchdog aktiv (das `_stopped_by_user`-Leck ist zu)

## Autoplay & Radio

- [ ] Autoplay-Button an, Queue leer laufen lassen → Nachfolger aus dem YouTube-Mix spielt automatisch (kein Titel aus `_recently_played`/`_recently_played_titles`)
- [ ] Autoplay über mehrere Songs: keine Cover-/Live-/Remix-/Sped-up-Variante eines kürzlich gespielten Songs, kein Genre-Bruch („kein Jazz nach Techno"), keine Schleifen
- [ ] Einzelnen Song per `!p` starten, **mitten im Song** Autoplay-Button an → binnen ~10 s steht der Nachfolger als „Als Nächstes" in der Karte; am Songende startet er ohne Lücke
- [ ] `!q` bei aktivem Autoplay mit vorgeladenem Kandidaten → Vorschau-Zeile „🔮 Als Nächstes (Autoplay): …" statt nummeriertem Eintrag
- [ ] `!p` während Autoplay → vorgeladener Autoplay-Song wird evicted, neuer Song spielt als Nächstes
- [ ] `!radio <Nr>` → Sender spielt; `!stop` → Radio aus, Queue bleibt erhalten
- [ ] Radio läuft, Songs in der Queue: `!now 2` → Radio endet, Song 2 spielt sofort (kein „Reconnect …“, Sender kommt nicht zurück); dasselbe mit pausiertem Sender (`!x`, dann `!now 1`)
- [ ] Radio läuft: `!eq flat` → nur die Bestätigung, Sender läuft ohne Unterbrechung weiter, `!q` zeigt keinen neuen Eintrag
- [ ] Senderstart und Songstart (auch `!seek`, gerade ladender Song): die ersten Sekunden klingen **nicht** beschleunigt
- [ ] `!radio <neue URL> Testsender` → „Neuer Sender … gespeichert“ erst nach ~5 s Ton; mit einer toten URL kommt keine Speicher-Meldung und `radio_stations.json` bleibt unverändert
- [ ] Senderwechsel bei laufendem Radio (`!radio <andere Nr>`, mehrmals hintereinander) → neuer Sender spielt, **keine** Meldung „Stream konnte nicht gestartet werden (Voice-Client noch belegt)", kein „Reconnect …"; `/debug` zeigt danach `radio` = neuer Sender und `is_playing: true`

## Persistenz & Neustart

- [ ] `!saveq <name>` / `!lists` / `!loadq <name>` → Roundtrip lädt die Queue unverändert
- [ ] `!pl` → Übersicht mit Auswahlmenü (Playlists, ⭐ Favoriten, 🕘 Letzte Session); Auswahl öffnet in derselben Nachricht die Titelliste; ◀/▶ blättern, ↩ Zurück
- [ ] Im Menü: ▶ Abspielen ersetzt die Queue und startet sofort (laufender Song endet), ➕ Einreihen hängt an, 🔀 Gemischt spielt in anderer Reihenfolge; bei laufendem Radio übernimmt die Playlist
- [ ] Im Menü: Titel auswählen → ✖ Titel entfernen (Rückmeldung nur für den Klickenden); ➕ Laufender Song; 🔎 Song hinzufügen (Eingabefenster, URL oder Suche) – Liste aktualisiert sich jeweils
- [ ] Im Menü: 💾 Queue speichern und 📥 YouTube-Import (Eingabefenster) legen neue Playlists an; ✏️ Umbenennen; 🗑️ Löschen verlangt zweiten Klick („Wirklich löschen?"); mit `ADMIN_ROLE_ID` beides nur für Rolle/Owner
- [ ] Textweg: `!pl play|shuffle|queue <name>`, `!pl add <name mit leerzeichen> <suche>`, `!pl remove <name> <nr>`, `!pl rename <alt> <neu>`, `!pl delete <name>`; `!pl save play` wird abgelehnt (reserviert)
- [ ] Menü läuft nach 3 min ab → Buttons verschwinden, Liste bleibt stehen
- [ ] Bot in keinem Voice-Channel: `!loadq <name>`, `!favs play`, `!replay` → Titel stehen in `!q`, Hinweis auf `!j`/`!resume`, kein Beitritt; nach `!j` + `!resume` spielt es
- [ ] `!loadq last` → lädt die Queue der letzten Session (`data/last_queue.json`); `!saveq last` wird abgelehnt (reserviert); Start bleibt bewusst mit leerer Queue
- [ ] `!debug on`/`!debug off` → Terminal wechselt zwischen voller Diagnose und „Wesentliches + Probleme" (in `off` erscheinen Songwechsel/Queue weiter, `[Prefetch]`/`[Progressiv]`/`[Resolve]` nicht); `bot.log` enthält in beiden Modi alles; `!debug` ohne Argument zeigt den Status
- [ ] Bot-Start mit veraltetem yt-dlp → eine WARNING-Zeile `[yt-dlp] Version … verfügbar` (auch im Quiet-Modus); kein Auto-Update
- [ ] Bot-Start mit `.env`, der Keys aus `.env.example` fehlen → eine Zeile `[Config] n Einstellung(en) nicht in .env – laufen auf Default: …` (auch im Quiet-Modus); bei vollständiger `.env` keine
- [ ] `!loop`-Zyklus: `None` → `song` → `queue` → `None` (Anzeige + Verhalten am Trackende)
- [ ] Bot-Neustart → zuletzt gespielte Songs sofort wieder spielfähig (Metadaten-Cache greift, keine Neu-Extraktion nötig)
- [ ] Buttons einer Now-Playing-Nachricht von **vor** dem Neustart klicken → ephemere Erklärung statt „Interaktion fehlgeschlagen", tote Buttons werden entfernt, V2-Karte wird zur Zeile `🎶 Titel` (ADR 0006)
- [ ] `!restart` aus laufendem Bot-Fenster → neues Konsolenfenster öffnet sich minimiert in der Taskleiste (kein Fokus-Klau, auch `start.bat`), altes schließt sich von selbst; `!score`-Zähler haben den Neustart überlebt (ADR 0003/0005)
- [ ] Strg+C im Bot-Fenster: 1× fragt nach, nach 5 s ohne Bestätigung „Abbruch – der Bot läuft weiter"; 2× (innerhalb 5 s) fährt herunter, Fenster schließt sich, `bot.log` endet mit `[Shutdown] Bot beendet.`

## Progressiver Download & Registry (ADR 0001/0002)

- [ ] Ungecachter kurzer Track (≤ 20 min, webm-Modus) → progressiver Start: Puffer-Log erscheint (`_wait_for_buffer`), Wiedergabe beginnt nach dem Startpuffer aus der wachsenden Datei (kein CDN-Stream)
- [ ] Resume bei überholtem Download: endet die wachsende Datei vorzeitig, setzt die Wiedergabe ~1 s vor der Hörposition fort (`_seek_offset`), Play-Count zählt nicht doppelt
- [ ] Skip während eines progressiven Tracks → nächster Track spielt, der geskippte wird **nicht** wieder vorn eingereiht (`_stop_for_advance`)
- [ ] Kein Doppel-Download: während ein progressiver Download läuft, denselben Track erneut anstoßen (Loop/`!replay`/`!eq`-Restart) → es startet kein zweiter Download; die INFO-Zeile `[Download] Bereits in Arbeit über <pfad> – kein zweiter Start` bleibt im Normalbetrieb aus (erscheint sie, wurde ein Kollisionsversuch abgewehrt — Ursache prüfen)
- [ ] Langer Track (> 20 min) → streamt direkt (kein Download startet, `data/downloads/` wächst nicht)

## Startlatenz & Cookie-Modus (ADR 0010, 0013)

- [ ] `!p <Suchbegriff>` bei leerer Queue → Ton nach ~3 s. Im Log steht **kein** `Sleeping … seconds as required by the site` und der Puffer ist nach ~1 s erreicht (`[Progressiv] Puffer erreicht (… nach …s)`)
- [ ] Erstes `!p`, Bot noch nicht im Channel → Suche läuft parallel zum Beitritt: `[p] Eingabe erhalten` → `[Nächster Track]` nicht länger als ~1,5 s; „Suche läuft…" erscheint kurz und verschwindet
- [ ] Kein `[yt-dlp] visionos scheiterte …` bei normalen Songs; taucht es öfter auf → `FAST_PLAYER_CLIENTS` neu messen (ADR 0013)
- [ ] Langer Track (> 20 min, z. B. Mix) → startet ohne 403; falls doch die TV-URL kommt, steht `[Stream] Warte …s bis YouTube die URL freigibt` im Log
- [ ] Reihenfolge im Log: `[Progressiv] Starte Hintergrund-Download` erscheint **vor** `[Progressiv] Laufenden Download adoptiert` — der Frühstart per `prime_first_hit` greift und `resolve_track` adoptiert ihn (kein zweiter Download)
- [ ] Alterssperre (braucht `YDL_COOKIES_FILE` oder `YDL_BROWSER` in der `.env`): bekanntes altersbeschränktes Video per `!p <URL>` → einmal `[Cookies] YouTube verlangt eine angemeldete Session (…)` + `[Cookies] Zweitversuch mit Cookies`, danach spielt der Track
- [ ] Nach diesem Umschalten laufen Folge-Tracks weiter (im Cookie-Modus, also wieder mit Werbepause — erwartet); erst ein Bot-Neustart geht zurück auf cookielos
- [ ] `!reloadcookies` → Bestätigung nennt die Cookie-Quelle; danach steht der Cookie-Modus (nächster ungecachter Track wartet die Werbepause ab)

## Voice-Reparatur & Diagnose

- [ ] **Regression „Ton weg nach Channel-Verlassen“:** `VOICE_CONTROL=true` + `VOICE_OWN_LISTEN=true`, `!listen` aus, Musik läuft → zweite Person kommt in den Channel, spricht, geht wieder → Musik läuft weiter. Stirbt die Verbindung doch: binnen ~30 s `[Voice] Sprachverbindung tot (…) – baue neu auf`, im Chat „🔌 Verbindung zu Discord war kurz weg – neu verbunden, weiter bei m:ss: **Titel**“, Song setzt an der Hörposition fort
- [ ] Netz ~2 min trennen (WLAN aus/an) während Musik läuft → nach Rückkehr `[Voice] Sprachverbindung … neu aufgebaut: <Channel>` + dieselbe Chat-Meldung, Song läuft an der Hörposition weiter (kein stummes „verbunden“)
- [ ] `curl http://127.0.0.1:8765/debug` (nur von localhost) → JSON-Schnappschuss; bei laufender Musik `voice_clients[].poller_dead` = `null`, `connected`/`playing` = `true`, `music.track` = laufender Song
- [ ] `python tools/logsummary.py` → Zeitleiste des letzten Laufs (Start, Songs, Warnungen, Gateway/Voice); `logs/bot.log` beginnt mit jedem Start frisch, `python tools/logsummary.py logs/bot.log.1` zeigt den vorherigen Lauf
- [ ] **Move-Schutz** (`MOVE_GUARD=true`, Bot-Rolle mit „Audit-Log anzeigen“): Musik läuft → zweiter Account zieht den Bot in einen anderen Channel → binnen ~2 s zurück, Chat „🔒 Verschieben darf mich nur der Bot-Owner …“, Musik läuft weiter. Owner zieht ihn → er bleibt, `[Move-Schutz] Owner hat mich … verschoben – bleibe`. Zweiter Account tippt `!j` aus anderem Channel → „🔒 Verschieben darf mich nur der Bot-Owner.“, Owner-`!j` klappt
- [ ] **Rauswurf-Schutz** (`MOVE_GUARD=true`, „Audit-Log anzeigen“): Musik läuft → zweiter Account trennt den Bot (Rechtsklick → *Trennen*) → binnen ~3 s wieder im Channel, Song setzt an der Hörposition fort, Chat „🔒 Rauswerfen darf mich nur der Bot-Owner …“. Owner trennt ihn → bleibt draußen, `[Move-Schutz] Owner hat mich rausgeworfen`. Zweiter Account `!l` → „🔒 Wegschicken darf mich nur der Bot-Owner.“; Owner-`!l` und Auto-Leave gehen ohne Rückkehr

- [ ] **Ton kommt an** ([ADR 0015](adr/0015-davey-unter-0-2-gepinnt.md)): Song läuft und ist hörbar; ein zweiter Zuhörer tritt **während** der Wiedergabe bei bzw. verlässt den Channel und kommt wieder → hört den Song sofort. Stille bei grünem Ring = `davey`-Version in der venv prüfen
- [ ] **Link ohne `!p`** (`LINK_CHANNEL_ID`, leer = `ONLINE_CHANNEL_ID`): im Bot-Channel nur einen YouTube-Link schicken → Song startet; Link mit Text daneben oder in einem anderen Kanal → nichts
- [ ] **Mix-Link** (`!p https://www.youtube.com/watch?v=…&list=RD…`) → nur der eine Song startet; ein Link mit `list=PL…` lädt weiter die Playlist
- [ ] **Online-Nachricht** (`ONLINE_CHANNEL_ID` gesetzt): nach `start.bat` und nach `!restart` genau eine stumme Nachricht im Kanal, `[INIT] Online-Nachricht gesendet in #…` im Log; mit `data/online_messages.txt` ein zufälliger Spruch daraus, ohne Datei der Standardtext; ein Gateway-Reconnect löst keine zweite aus
- [ ] **Beitritt beim Start** (`AUTO_JOIN_OWNER=true`): als Owner in einem Voice-Channel sitzen, `start.bat` und `!restart` → der Bot kommt jeweils von selbst dazu, `[Auto-Join] Nach dem Start beim Owner in …` im Log; mit `VOICE_CONTROL` hört er ab dem ersten getippten Befehl zu. In keinem Channel sitzen → er bleibt draußen, `!p` holt ihn wie bisher

## Musik und DM-Bot (ADR 0016)

- [ ] Song läuft, DM-Bot spricht mehrere Sätze → Musik stoppt, bleibt zwischen den Sätzen still und setzt ~5 s nach dem letzten an der Hörposition fort (`[DMBridge] … angehalten` / `Musik geht weiter`). Spielt sie zwischen den Sätzen an: `DM_RESUME_SECONDS` erhöhen
- [ ] Der DM-Bot läuft dabei normal weiter (keine Timeouts, nächster Satz kommt direkt)
- [ ] Song mit `!x` pausiert, DM-Bot spricht → bleibt still; `!resume` setzt an der Position fort
- [ ] Radio läuft, DM-Bot spricht → Sender startet danach neu, ohne Reconnect-Meldung
- [ ] `!stop` in den Sekunden nach der Sprachausgabe → es bleibt still

## Sprachsteuerung (ADR 0011)

Voraussetzung: `VOICE_CONTROL=true` in der `.env`, Bot neu gestartet.

- [ ] `!listen` ohne Argument → meldet "Mithören: **aus**"
- [ ] `!listen on` → Bestätigung im Chat, `[Voice-Listen] Aktiviert` im Terminal
- [ ] Bridge-Weg ohne Mikrofon prüfen (eigene User-ID einsetzen):
      `curl -X POST http://127.0.0.1:8765/command -H "Content-Type: application/json" -d "{\"text\":\"yo bot spiel mal Bohemian Rhapsody\",\"user_id\":\"<ID>\"}"`
      → Bestätigung im Chat, Song startet, `[Sprachbefehl] (bridge)` im Terminal
- [ ] Satz ohne Weckwort schicken → HTTP 200 `no_wake_word`, **nichts** im Chat
- [ ] Unverständlicher Satz mit Weckwort → Rückfrage im Chat, HTTP 200
- [ ] `!listen off`, dann erneut posten → `disabled`, kein Command
- [ ] Während die DM-Bridge spricht posten → `dm_speaking`, kein Command
- [ ] **Regression zur stop()-Falle:** Song läuft, `!s` drücken → Wiedergabe
      wechselt normal (bei aktivem eigenem Zuhören muss es danach weiterhören)
- [ ] `!help` zeigt `!listen on|off`
- [ ] 🎙️-Knopf auf der Karte: Klick → grün, noch ein Klick → grau, beides ohne Meldung im Chat; `!listen` zeigt denselben Knopf,
      beide bleiben gleich
- [ ] Nach dem Bot-Start `!j` (oder `!p`) → hört ohne Meldung von selbst zu (Knopf grün), Sprachbefehl geht; `!l`, dann `!j` → wieder an
- [ ] `!listen off`, dann `!l` und `!j` → bleibt aus

### Eigenes Zuhören (VOICE_OWN_LISTEN=true, Neustart nötig)

- [ ] `!j`, dann `!listen on` → nach ein paar Sekunden „Ich höre jetzt zu“
- [ ] `nvidia-smi` zeigt ~2,5 GB mehr belegten Speicher
- [ ] "yo bot spiel mal Bohemian Rhapsody" sprechen → Bestätigung + Song
- [ ] Normal weiterreden ohne Weckwort → nichts im Chat, `[STT]`-Zeilen ohne Wortlaut in bot.log; mit `!debug on` steht der Satz im Terminal
- [ ] „…, spiel Don't Stop Me Now“ → sucht den Song, stoppt nicht
- [ ] Song läuft, `!s` drücken → danach **weiterhin** auf Sprache reagieren
      (das ist die stop()-Falle: `stop()` würde auch das Zuhören beenden)
- [ ] DM-Bot in den Channel holen → Meldung über Quellenwechsel, `nvidia-smi`
      zeigt den Speicher wieder frei
- [ ] DM-Bot verlässt den Channel → nach ~10 s lädt das Modell wieder
- [ ] `!listen off` → Zuhören endet, Modell wird freigegeben
