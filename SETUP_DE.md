# Setup & Betrieb

## 1. Voraussetzungen

- Python 3.10+ (CI testet mit 3.12)
- FFmpeg im PATH
- Node.js im PATH (für YouTube-Signatur-Solver)

## 2. Installation

**Windows (primärer Weg):**

```bat
git clone https://github.com/Pr0degie/musicbot.git
cd musicbot
install.bat
```

`install.bat` legt das venv an, installiert die Dependencies, prüft/installiert
FFmpeg via winget und erstellt einen `.env`-Rohling.

**Linux / macOS (manuell):**

```bash
git clone https://github.com/Pr0degie/musicbot.git
cd musicbot
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

**Optional – eigenes Zuhören** (`VOICE_CONTROL=true` und `VOICE_OWN_LISTEN=true`, d. h. der Bot erkennt
Sprache selbst, wenn der DM-Bot nicht im Voice-Channel sitzt): `pip install -r requirements-voice.txt`
(faster-whisper, numpy, discord-ext-voice-recv). Zusammen mit dem DM-Bot nicht nötig – der bringt seine eigene
Spracherkennung mit und schickt die erkannten Sätze per `POST /command`. Ohne diese Pakete läuft der Bot
unverändert.

## 3. Konfiguration (`.env`)

`.env`-Datei im Projektordner anlegen:

```
DISCORD_TOKEN=dein_token_hier
```

Optionale Cookie-Variablen für YouTube-Authentifizierung — eine von beiden setzen, und nur, wenn es die Quelle gibt (→ Abschnitt 4):

```
YDL_COOKIES_FILE=/pfad/zur/cookies.txt
YDL_BROWSER=firefox
```

Optionale Spracheinstellung:

```
LANGUAGE=de
```

Optionale DM-Bridge-Variablen (nur für das KI-Dungeon-Master-Setup — für normale Nutzung Default lassen):

```
DM_BRIDGE_HOST=127.0.0.1
DM_BRIDGE_PORT=8765
DM_BRIDGE_SECRET=
DM_RESUME_SECONDS=5
```

| Variable | Zweck |
|---|---|
| `DISCORD_TOKEN` | Discord-Bot-Token (erforderlich) |
| `YDL_COOKIES_FILE` | Pfad zu einer exportierten `cookies.txt` — hat Vorrang vor Browser-Extraktion |
| `YDL_BROWSER` | Browser für Live-Cookie-Extraktion (`firefox`, `chrome`, …; Standard leer = keine Browser-Cookies) — nur lokal, nicht auf Servern ohne GUI. Greift erst, wenn der Cookie-Modus anspringt (→ Abschnitt 4) |
| `LANGUAGE` | Bot-Sprache: `en` (Standard) oder `de` |
| `BABA_PLAYLIST_URL` | Playlist-URL, die `!baba` abspielt. Leer (Standard) = der Befehl meldet nur, dass keine eingetragen ist |
| `DM_BRIDGE_HOST` | DM-Bridge-HTTP-Host. `127.0.0.1` (Standard) = lokaler Pfad-Modus; LAN-/Tailscale-IP oder `0.0.0.0` = Remote-Byte-Modus |
| `DM_BRIDGE_PORT` | DM-Bridge-HTTP-Port (Standard `8765`) |
| `DM_BRIDGE_SECRET` | Gemeinsames Secret für die DM-Bridge-Auth. Leer + `127.0.0.1` = ohne Secret; **erforderlich** bei jedem Nicht-Localhost-Host |
| `DM_RESUME_SECONDS` | Unterbricht der DM-Bot Musik, setzt sie an der Hörposition fort, sobald so viele Sekunden keine Sprachausgabe mehr kam (`1`–`600`, Standard `5`) |
| `LOG_MODE` | Terminal-Ausgabe: `quiet` (Standard, Wesentliches + Probleme) oder `debug` (volle Diagnose); zur Laufzeit umschaltbar mit `!debug on\|off` |

Alle weiteren Einstellungen (Security-Flags, Limit für den Download-Cache,
Sprachsteuerung) sind in [`.env.example`](.env.example) dokumentiert. Bei jedem
Start loggt der Bot eine `[Config]`-Zeile mit den Keys aus `.env.example`, die
in deiner `.env` fehlen — die laufen dann einfach auf ihrem Standardwert.

## 4. YouTube-Authentifizierung (Cookies)

Der Bot läuft **standardmäßig ohne Cookies** und schaltet erst auf Cookie-Auth um,
wenn YouTube sie tatsächlich verlangt — altersbeschränkte Videos, Mitglieder-Inhalte
oder eine `Sign in to confirm you're not a bot`-Sperre. Der erste solche Fehler löst
einen automatischen Zweitversuch mit Cookies aus, danach bleibt der Cookie-Modus für
den Rest des Prozesses an (→ [ADR 0010](docs/adr/0010-cookielos-zuerst-cookie-fallback.md)).

Der Grund ist Tempo, nicht Bequemlichkeit: Eine angemeldete Session bekommt
Pre-Roll-Werbung, und yt-dlp muss deren Überspringzeit abwarten, bevor das erste
Audio-Byte kommt (vorher antwortet das CDN mit `403`). Das kostet bei jedem
ungecachten Track 5–6 s — cookielos startet ein Song in etwa 3 s statt 13 s, bei
identischer Audioqualität.

Cookies einzurichten ist daher **empfohlen, aber optional**: Sie sind das
Sicherheitsnetz für die Fälle oben. Standardmäßig ist keine Quelle eingetragen;
ohne sie scheitern diese Videos einfach mit YouTubes Fehlermeldung. Für
Browser-Cookies `YDL_BROWSER` (z. B. `firefox`) in der `.env` setzen.

### Server-Setup (empfohlen)

Cookies aus einem eingeloggten Browser exportieren und hochladen:

```bash
yt-dlp --cookies-from-browser firefox --cookies cookies.txt --skip-download <beliebige-youtube-url>
scp cookies.txt user@server:/pfad/zu/MusicBot/cookies.txt
```

In `.env` setzen:
```
YDL_COOKIES_FILE=/pfad/zu/MusicBot/cookies.txt
```

### Cookie-Erneuerung

Cookies halten ca. 1–3 Monate. Wenn YouTube wieder blockiert:

1. Cookies erneut exportieren (Befehl oben)
2. Hochladen via SCP
3. `!reloadcookies` in Discord — lädt ohne Bot-Neustart neu und schaltet den
   Cookie-Modus auch dann ein, wenn der Bot gerade cookielos läuft

### Troubleshooting: Browser-Cookie-Extraktion (`YDL_BROWSER`)

`cookiesfrombrowser` liest die Cookie-DB direkt aus einem lokal installierten
Browser. Praktisch für lokale Entwicklung, aber fragil — nur als Fallback
empfohlen. Wenn es scheitert, lieber die **`cookies.txt`-Route** unten nehmen.

**`ERROR: Could not copy Chrome cookie database` (yt-dlp [#7271](https://github.com/yt-dlp/yt-dlp/issues/7271))**

Zwei Ursachen:

1. **Chrome läuft noch** → die Cookie-DB ist gesperrt. Chrome *komplett*
   schließen, inkl. Hintergrundprozesse (System-Tray / unter Windows
   `taskkill /F /IM chrome.exe`), dann Bot neu starten.
2. **Chrome ≥ 127 (Windows): App-Bound Encryption** → Cookies sind verschlüsselt,
   yt-dlp kann sie *auch bei geschlossenem Chrome* nicht lesen. Dafür gibt es
   keinen zuverlässigen Fix bei der Direkt-Extraktion — nimm die
   `cookies.txt`-Route unten.

**Firefox-Extraktion scheitert auch (`could not find ... cookies database` / leere Cookies)**

Meist eine dieser Ursachen:

- Im betreffenden Firefox-Profil nicht wirklich bei YouTube eingeloggt.
- Mehrere Profile — yt-dlp nimmt das Default-Profil, das evtl. nicht das
  eingeloggte ist. Gezielt ein Profil ansprechen: `YDL_BROWSER=firefox:<Profilname>`
  (Profilname via `about:profiles`), z. B. `firefox:default-release`.
- Snap-/Flatpak-Firefox (Linux) legt das Profil in einem ungewöhnlichen Pfad ab,
  den yt-dlp nicht findet → nimm die `cookies.txt`-Route.

### Empfohlener Fallback: `cookies.txt` exportieren (browser-unabhängig)

Umgeht die Browser-Extraktion komplett — funktioniert unabhängig von
Chrome-/Firefox-Update-Problemen und sogar bei geöffnetem Browser:

1. Browser-Extension **„Get cookies.txt LOCALLY"** installieren, auf
   `youtube.com` eingeloggt die `cookies.txt` exportieren.
2. In die `.env` (hat Vorrang vor `YDL_BROWSER`, der Browser wird dann gar nicht
   mehr angefasst):
   ```
   YDL_COOKIES_FILE=C:\pfad\zur\cookies.txt
   ```
3. `!reloadcookies` in Discord ausführen — kein Neustart nötig.

> Sicherheitshinweis: Die `cookies.txt` enthält deine YouTube-Session.
> Nicht committen, nicht teilen — lokal halten / aus git heraushalten (`.gitignore`).

### EJS Signature Solver

yt-dlp benötigt Node.js im PATH sowie `yt-dlp[default]` für YouTube-Signatur-Challenges:

```bash
pip install "yt-dlp[default]"
```

Unter Windows erledigt `start.bat` das bei jedem Start; unter Linux/macOS einmal nach
`pip install -r requirements.txt` ausführen (das installiert nur das nackte `yt-dlp`) und zum
Aktualisieren erneut.

`js_runtimes: {node: {}}` ist bereits für alle ydl-Instanzen konfiguriert (`_quiet_opts()` in
`cogs/downloader_ydl.py`).

## 5. Starten

**Windows (primärer Weg):**

```bat
start.bat
```

Aktiviert das venv (falls vorhanden), aktualisiert yt-dlp (ohne Internet startet
der Bot mit der installierten Version) und startet `python main.py` in einem
eigenen Konsolenfenster — das `start.bat`-Fenster schließt sich sofort. Das
Bot-Fenster startet minimiert in der Taskleiste und bekommt keinen Fokus, legt
sich also nie über ein Vollbildspiel. Strg+C
im Bot-Fenster ist zweistufig: einmal drücken fragt nach, ein zweites Mal
innerhalb von 5 s fährt geordnet herunter (ein drittes bricht hart ab).
`!restart` öffnet ein neues (ebenfalls minimiertes) Konsolenfenster; das alte
schließt sich von selbst.

**Linux / macOS:**

```bash
python main.py
```

## 6. Voice- & Auto-Disconnect-Verhalten

Der Bot verlässt den Voice-Channel in zwei Fällen automatisch:

- **Keine User mehr im Channel** → nach 5 Min (`AUTO_LEAVE_SECONDS = 300`).
- **Lange keine Wiedergabe** → nach 2 h Stille (`IDLE_LEAVE_SECONDS = 7200`).
  Discord wirft stille Voice-Verbindungen ohnehin nach ~80 Min mit Fehler **1006**
  weg; freiwilliges Verlassen vermeidet, auf einer toten Verbindung zu sitzen.

Passiert ein 1006-Abbruch *während* der Wiedergabe, reconnectet discord.py
automatisch, und ein eingebauter **Reconnect-Watchdog** startet den nächsten Track
neu, falls die Wiedergabe hängen blieb — transparent, ohne Konfiguration. Diese
Reconnects werden als ruhige INFO-Zeile statt als roter Traceback geloggt; eine
solche Zeile gelegentlich in `bot.log` zu sehen ist also normal.

Fällt die Netzverbindung zu Discord länger weg (oder stirbt die Sprachverbindung
still), baut der Bot die Sprachverbindung selbst neu auf, setzt den Song an der
aktuellen Stelle fort und schreibt einen kurzen Hinweis in den Chat
(`🔌 … neu verbunden`).

**Sprachsteuerung** (`VOICE_CONTROL=true`, fürs eigene Zuhören zusätzlich `VOICE_OWN_LISTEN=true` → Abschnitt 2): Der Bot hört zu, sobald er in einem Voice-Channel ist
(`VOICE_AUTO_LISTEN=false` = erst nach `!listen on` oder dem 🎙️-Knopf). Er transkribiert dabei alles,
was im Channel gesprochen wird — sag den anderen Bescheid. Sätze ohne Weckwort stehen nur bei
`!debug on` im Wortlaut im Log. Eigenes Weckwort: `VOICE_WAKE_WORDS=wort1,wort2`.

**Links ohne `!p`** (`LINK_CHANNEL_ID=<Kanal-ID>`): In diesem Kanal reicht ein YouTube-Link als
Nachricht, der Bot spielt ihn wie `!p`. Leer = derselbe Kanal wie `ONLINE_CHANNEL_ID`, `0` = aus.

**Online-Nachricht** (`ONLINE_CHANNEL_ID=<Kanal-ID>`, standardmäßig aus): Nach jedem Start
(auch nach `!restart`) schreibt der Bot einmal `🟢 Bin online` in diesen Kanal — praktisch,
weil das Bot-Fenster minimiert startet. Die Nachricht geht stumm raus (keine
Benachrichtigung). Für eigene Sprüche `data/online_messages.txt` anlegen (eine Zeile = ein
Spruch, `#`-Zeilen sind Kommentare): bei jedem Start kommt zufällig einer davon.

**Beitritt beim Start** (`AUTO_JOIN_OWNER=true`, standardmäßig aus): Nach jedem Start (auch nach
`!restart`) kommt der Bot in den Voice-Channel, in dem der Bot-Owner gerade sitzt. Sitzt du in
keinem, bleibt er draußen, bis `!j` oder `!p` kommt.

**Move-Schutz** (`MOVE_GUARD=true`, standardmäßig aus): Nur der Bot-Owner darf den Bot in
einen anderen Voice-Channel verschieben oder rauswerfen. Zieht ihn jemand anderes weg oder
trennt ihn, kommt er sofort zurück und spielt an der Stelle weiter; `!j` aus einem anderen
Channel und `!l` sind dann Owner-only. Damit er dein eigenes Verschieben erkennt, braucht er
das Recht **Audit-Log anzeigen**; ohne geht er immer zurück und du nutzt `!j` bzw. `!l`.

**Selber Voice-Channel** (`REQUIRE_SAME_VOICE=true`, standardmäßig aus): Alles, was die
Wiedergabe steuert, geht nur für Mitglieder, die im Voice-Channel des Bots sitzen – die
Steuerbefehle, jeder Button, einen Sender per `!radio` starten und `!l`. `!j` holt den Bot
nicht von Leuten weg, die ihm zuhören (wohl aber, wenn er allein sitzt oder gar nicht
verbunden ist). Einreihen mit `!p` / `!next` bleibt für alle offen, außer während ein
Radiosender läuft, denn dann würden sie ihn beenden. Der Bot-Owner ist nie eingeschränkt.

## 7. Logs & Fehlersuche

- `logs/bot.log` enthält immer die volle Diagnose, unabhängig von `LOG_MODE`/`!debug`;
  nur die alltäglichen `packets were lost`-Zeilen vom Zuhören fehlen mit Absicht.
  Es rotiert bei jedem Start: der aktuelle Lauf steht in `logs/bot.log`, die zehn
  vorherigen bleiben als `logs/bot.log.1` (vorheriger) … `logs/bot.log.10` erhalten.
  Startfehler landen ebenfalls dort, weil sich das `start.bat`-Fenster sofort
  schließt.
- `python tools/logsummary.py` verdichtet den letzten Lauf zu einer Zeitleiste
  (Warnungen, Fehler, Voice-/Gateway-Ereignisse, Befehle, Songs). `--list` zeigt
  alle Läufe einer Datei, `-n 30` nur die letzten 30 Ereignisse,
  `python tools/logsummary.py logs/bot.log.1` den vorherigen Lauf.
- Solange der Bot läuft, liefert `GET /debug` an der DM-Bridge (Standard
  `http://127.0.0.1:8765/debug`) einen Zustands-Schnappschuss als JSON — es
  antwortet nur auf Anfragen von derselben Maschine.
- **Der Bot „spielt", Discord zeigt den grünen Ring, aber niemand hört etwas:**
  `venv\Scripts\python.exe -m pip list` prüfen — steht dort `davey` 0.2 oder neuer,
  passt die Sprachverschlüsselung nicht zu discord.py 2.7.1. `install.bat` erneut
  ausführen (`requirements.txt` pinnt `davey==0.1.7`) und den Bot neu starten.
