# 🎵 Discord Musikbot

Ein modularer Discord-Musikbot mit yt_dlp, FFmpeg, Buttons und Equalizer-Profilen.  
Geschrieben mit [discord.py](https://discordpy.readthedocs.io/en/stable/) und [yt_dlp](https://github.com/yt-dlp/yt-dlp).

---

## Features

- YouTube-Links, Playlists und Suchbegriffe abspielen
- Steuerbuttons direkt in Discord: ⏮️ ⏸️/▶️ ⏭️ 🔁 🔂 ❌ ⭐ (gemeinsame Favoriten); ⏮️ geht mehrere Songs zurück
- Autoplay: sucht automatisch den nächsten Song wenn die Queue leer läuft
- Equalizer-Presets: `bassboost`, `flat`, `vocalboost`, `superbass`, `punchy`, `nightcore`, `karaoke`, `8d`
- Audioformat: `webm` (Standard – YouTubes Opus-Ton, ohne Umwandlung beim Download) oder `mp3`
- Internet-Radio via direktem Stream
- Queue-Verwaltung mit Speichern/Laden, Shuffle, Loop-Modus
- Playlists: speichern, bearbeiten und abspielen über `!pl` — mit Button-Menü, YouTube-Playlist-Import und den gemeinsamen Favoriten
- Schneller Start: neue Songs laufen nach ~3 s (Wiedergabe beginnt schon während des Downloads); kurze Songs werden gecacht, lange (>20 min) gestreamt
- Auto-Leave: Bot verlässt den Voice-Channel wenn alle User weg sind oder nach 2 h Inaktivität
- Voice-Stabilität: Reconnect-Watchdog setzt die Wiedergabe nach Discord-Abbrüchen (Code 1006) fort; nach einem Netzabbruch baut der Bot die Sprachverbindung selbst neu auf und schreibt einen Hinweis in den Chat
- Move-Schutz (optional): nur der Owner darf den Bot verschieben oder rauswerfen, alles andere macht er rückgängig
- Sprachsteuerung („yo bot, spiel mal …") — optional, standardmäßig aus (`VOICE_CONTROL`, fürs eigene Zuhören zusätzlich `VOICE_OWN_LISTEN`); eingeschaltet hört der Bot im Voice-Channel von selbst zu, Weckwort über `VOICE_WAKE_WORDS`

---

## Befehle (Prefix: `!`)

**Wiedergabe**

| Befehl | Funktion |
|---|---|
| `!p <url/suche>` | Musik abspielen — YouTube-URL, Playlist oder Suchbegriff (im Bot-Channel reicht der Link allein, siehe `LINK_CHANNEL_ID`) |
| `!next <url/suche>` | Song als nächsten in die Queue legen |
| `!s` | Überspringen |
| `!x` | Pause |
| `!resume` | Fortsetzen |
| `!now <url/suche/n>` | Song sofort abspielen, aktuellen überspringen — auch Queue-Position `n` |
| `!seek <zeit>` | Position springen — z.B. `1:23` oder `83` |
| `!replay` | Letzten Song nochmal in die Queue |

**Queue**

| Befehl | Funktion |
|---|---|
| `!q` | Queue anzeigen (paginiert), Song per Auswahlmenü entfernen oder vorziehen |
| `!shuffle` | Queue mischen |
| `!clear` | Stopp + Queue leeren (30 s lang rückgängig machbar) |
| `!remove <n>` | Song an Position `n` entfernen |
| `!move <n\|titel>` | Song nach vorne schieben — per Position oder Titelsuche |
| `!loop` | Loop-Modus: aus → Song → Queue → aus |
| `!saveq <name>` | Aktuelle Queue speichern |
| `!loadq <name>` | Gespeicherte Queue laden |
| `!loadq last` | Queue der letzten Session laden |
| `!lists` | Gespeicherte Queues auflisten |
| `!pl` (`!playlist`) | Playlist-Menü mit Buttons: Playlist auswählen, dann abspielen, einreihen, mischen, Titel hinzufügen/entfernen, umbenennen, löschen; Queue speichern oder YouTube-Playlist importieren. Favoriten und letzte Session stehen mit in der Liste |
| `!pl <name>` | Playlist direkt öffnen |
| `!pl play\|shuffle\|queue <name>` | Sofort abspielen (ersetzt die Queue), gemischt abspielen oder an die Queue hängen |
| `!pl save <name>` · `!pl add <name> [url/suche]` · `!pl remove <name> <nr>` | Queue speichern · laufenden Song (oder URL/Suchtreffer) hinzufügen · Titel entfernen |
| `!pl rename <alt> <neu>` · `!pl delete <name>` · `!pl import <playlist-url> [name]` | Umbenennen/Löschen (Admin-Rolle, falls gesetzt) · YouTube-Playlist speichern, ohne sie abzuspielen |

**Audio & Radio**

| Befehl | Funktion |
|---|---|
| `!eq <preset>` | Equalizer-Preset setzen (ohne Argument: Liste) |
| `!format <typ>` | Audioformat wechseln: `mp3` oder `webm` |
| `!radio` | Senderliste anzeigen |
| `!radio <nr/name>` | Sender abspielen |
| `!radio <url> [Name]` | Stream abspielen & speichern (sobald er einige Sekunden lief) |
| `!radio delete <nr/name>` | Sender löschen |
| `!radio rename <nr/name> <neuer name>` | Sender umbenennen |
| `!stop` | Wiedergabe/Radio stoppen (Queue bleibt erhalten) |

**Sonstiges**

| Befehl | Funktion |
|---|---|
| `!score` | Top-10 der meistgespielten Songs |
| `!fav` | Laufenden Song in die gemeinsamen Favoriten aufnehmen/entfernen (auch ⭐ auf der Karte) |
| `!favs` | Favoriten anzeigen · `!favs play` reiht alle ein · `!favs remove <n>` |
| `!baba` | Playlist aus `BABA_PLAYLIST_URL` (`.env`) abspielen |
| `!text` | Songtext abrufen |
| `!stats` | Bot-Statistiken (RAM, CPU, Cache) |
| `!help` / `!h` | Befehlsübersicht (blätterbar) |
| `!j` / `!l` | Voice-Channel beitreten / verlassen |
| `!dm` | DM-Bridge-Status anzeigen (KI-Dungeon-Master-Audioausgabe) |
| `!reloadcookies` | `cookies.txt` neu laden ohne Bot-Neustart |
| `!listen on\|off` | Sprachsteuerung an/aus, auch per 🎙️-Knopf (setzt `VOICE_CONTROL=true` voraus) |
| `!debug on\|off` | Terminal-Ausgabe: volle Diagnose oder nur das Wesentliche (`bot.log` ist immer vollständig, nur die alltäglichen `packets were lost`-Zeilen fehlen) |
| `!restart` | Bot neu starten (nur Owner) — Windows: neues (minimiertes) Konsolenfenster, Linux: in-place |

---

## Projektstruktur

```
├── main.py                    # Einstiegspunkt
├── config.py                  # Env-Variablen laden
├── cogs/
│   ├── music.py               # Kern: Queue, EQ, Autoplay, !text, !format
│   ├── music_playback.py      # PlaybackMixin: play_next, FFmpeg-Quellen, Now-Playing-Karte
│   ├── music_track_end.py     # TrackEndMixin: Track-Ende (Resume, Stream-Retry, Loop, nächster Track)
│   ├── music_enqueue.py       # EnqueueMixin: Such-/URL-Flow von !p, !next, !now
│   ├── music_dm_resume.py     # DmResumeMixin: setzt Musik nach der DM-Sprachausgabe fort
│   ├── music_prefetch.py      # PrefetchMixin: stößt das Vorladen der nächsten Songs an
│   ├── music_voice_ui.py      # Join/Leave/Idle, Watchdog, Voice-Reparatur, Fortschrittsbalken
│   ├── music_voice_guard.py   # VoiceGuardMixin: Move-/Rauswurf-Schutz (MOVE_GUARD)
│   ├── music_radio.py         # RadioMixin: Internet-Radio (!radio)
│   ├── music_stats.py         # StatsMixin: !score, !stats
│   ├── music_queue_io.py      # QueuePersistenceMixin: !saveq, !loadq, !lists
│   ├── music_favorites.py     # FavoritesMixin: !fav, !favs, ⭐ (data/favorites.json)
│   ├── music_playlists.py     # PlaylistMixin: !playlist / !pl (Playlists verwalten und abspielen)
│   ├── downloader.py          # Downloader: resolve_track-Phasen (Datei, progressiver Download oder Stream)
│   ├── downloader_ydl.py      # yt_dlp-Instanzen (schneller YouTube-Client), Cookie-Modus, Extraktion
│   ├── downloader_cache.py    # Metadaten-Cache (data/metadata_cache.json)
│   ├── downloader_prefetch.py # Prefetch des nächsten Queue-/Autoplay-Songs
│   ├── downloader_cleanup.py  # data/downloads/-Cleanup (DOWNLOADS_MAX_MB)
│   ├── downloader_progressive.py # Progressiver Download (Wiedergabe startet schon während des Downloads)
│   ├── presets.py             # EQ-Filterketten
│   ├── basic.py               # !j, !l, !ping, !echo, !help, !debug, !restart
│   ├── dm_bridge.py           # HTTP-Audio-Ausgabe-Bridge für KI-Dungeon-Master (localhost-Pfad + Remote-Byte-Modus)
│   ├── voice_listen.py        # Sprachsteuerung (!listen)
│   └── voice_sink.py          # Audio-Empfang fürs eigene Zuhören (voice_recv)
├── views/
│   ├── music_controls.py      # Now-Playing-Karte + Buttons (Zurück, Pause/Fortsetzen, Skip, Autoplay, Loop, Leeren, Favorit, Zuhören)
│   ├── queue_view.py          # Paginierte Queue-Ansicht
│   ├── playlist_view.py       # Playlist-Menü (!pl): Übersicht + Detailansicht mit Buttons
│   ├── listen_view.py         # Zuhören-Knopf an der !listen-Nachricht
│   └── help_view.py           # Paginierte !help-Ansicht
├── utils/                     # logger (Konsole + logs/bot.log), paths (data/, logs/), files.safe_unlink, i18n.t, voice, text, ffmpeg, checks, …
├── tools/
│   ├── logsummary.py          # Zeitleiste des letzten Laufs aus logs/bot.log
│   └── multi_bots.py          # Mehrere Bot-Instanzen parallel (docs/multi-bots.md)
├── locales/
│   ├── en.json                # Englische Texte
│   └── de.json                # Deutsche Texte
├── data/                      # Laufzeitdaten, legt der Bot selbst an (nicht in git)
│   ├── downloads/             # Audio-Cache
│   ├── playlists/             # Gespeicherte Queues / Playlists (!saveq, !loadq, !pl)
│   ├── online_messages.txt    # Optional: eigene Sprüche für die Online-Nachricht (eine Zeile = ein Spruch)
│   └── *.json                 # last_queue, metadata_cache, play_counts, favorites
├── logs/                      # bot.log (aktueller Lauf) + bot.log.1 … .10 (vorherige Läufe)
└── tests/                     # pytest-Suite
```

---

## Sprache

Die Bot-Sprache wird über die Variable `LANGUAGE` in `.env` gesetzt:

```env
LANGUAGE=en   # Englisch (Standard)
LANGUAGE=de   # Deutsch
```

---

## Setup

→ Siehe [`SETUP_DE.md`](SETUP_DE.md)
