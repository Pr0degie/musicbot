# Architektur

Beschreibung des Ist-Zustands. Das **Warum** hinter den Entscheidungen steht in [`docs/adr/`](adr/README.md);
die Regeln, die nie gebrochen werden dürfen, in `CLAUDE.md` → *Invarianten*.

Vier Cogs, geladen in `main.py` → `setup_hook`: `BasicCommands`, `MusicCommands`, `DMBridge`, `VoiceListen`.
Antworttexte kommen über `utils/i18n.t()` aus `locales/de.json`/`locales/en.json` (`LANGUAGE`, Default `en`).

## Themen

| Datei | Inhalt |
|---|---|
| [`architecture/playback.md`](architecture/playback.md) | Playback-Flow, Race-Schutz & Stream-Retry, Now-Playing-Karte, Streaming vs. Download, Prefetch, Persistenz, Audio-Config |
| [`architecture/voice-connection.md`](architecture/voice-connection.md) | Auto-/Idle-Leave, Watchdog, Voice-Reparatur nach Gateway-Abbruch, toter Voice-Poller |
| [`architecture/autoplay-radio.md`](architecture/autoplay-radio.md) | Autoplay-Auswahl, Prefetch, Radio |
| [`architecture/logging.md`](architecture/logging.md) | Terminal-Modi, Tags, bot.log-Rotation, Fehlersuche (`/debug`, `tools/logsummary.py`) |
| [`architecture/security.md`](architecture/security.md) | Security-Flags, URL-Check, YouTube-Cookies |
| [`architecture/sprachsteuerung.md`](architecture/sprachsteuerung.md) | Parser, zwei Eingänge, eigenes Zuhören, DM-Bot-Weiche |

## Cogs & Module

- **`cogs/basic.py`** — `BasicCommands`: `!j`, `!l`, `!ping`, `!echo`, `!help` (→ `views/help_view.py`
  `HelpView`), `!debug on|off` (Terminal-Modi → [logging.md](architecture/logging.md)); außerdem `!restart`
  (Mechanik → [ADR 0003](adr/0003-windows-native-zielplattform.md)).
- **`cogs/music.py`** — `MusicCommands`: queue, FFmpeg playback, EQ presets (`cogs/presets.py` → `EQ_PRESETS`),
  autoplay; delegates all yt_dlp work to `self.dl`. Alles Weitere steckt in Mixins — same instance state,
  registered as cog commands via the MRO (Zerlegung → [ADR 0009](adr/0009-music-cog-mixin-zerlegung.md)):
  - **`cogs/music_playback.py`** — `PlaybackMixin`: `play_next`-Orchestrator (delegiert an
    `_handle_queue_empty`, `_build_audio_source`, `_make_after_playing`, `_snapshot_track_state`,
    `_build_np_view`, `_schedule_background_work`, `_skip_broken_track` → [playback.md](architecture/playback.md)),
    `_stop_for_advance`. Zwei Helfer für alle Mixins der Cog: `_start_or_prefetch` (nach dem Einreihen starten
    oder vorladen) und `_wait_playback_done` (auf das Ende des vorherigen Players warten, `False` bei Timeout).
    Erbt die vier Mixins darunter; `MusicCommands` bindet nur `PlaybackMixin` ein.
  - **`cogs/music_track_end.py`** — `TrackEndMixin`: `_make_after_playing(run)` (Thread-Callback, der die
    Track-Ende-Logik per `utils.tasks.run_on_loop` auf den Event-Loop reicht), `_on_track_end` (die Logik in benannten
    Schritten) und das Wertobjekt `TrackRun`.
  - **`cogs/music_enqueue.py`** — `EnqueueMixin`: der gemeinsame Such-/URL-Flow von `!p`/`!next`/`!now` in vier Helpern:
    `_stop_radio_for_takeover` (Radio-Vorspann), `_extract_info_or_report` (yt_dlp-Fetch + Fehlermeldung,
    Sentinel `_YTDLP_FAILED`), `_search_and_enqueue` (ytsearch3-Zweig; Insert-Politik/Eviction/i18n-Keys als
    Parameter — Semantik-Unterschiede der drei Befehle stehen in der Docstring), `_fetch_single_track_info`
    (URL-Zweig von `!next`/`!now`; `!p` behält seinen eigenen wegen Playlist-Support + Duplikat-Warnung).
    Dazu `search_query` und `start_early`.
  - **`cogs/music_prefetch.py`** — `PrefetchMixin`: stößt das Vorladen an (`_prefetch_upcoming`, `_kick_prefetch`,
    `_restart_prefetch`, `_prefetch_autoplay`, `_kick_autoplay_prefetch` beim Einschalten mitten im Song) und nimmt den Autoplay-Song wieder aus der Queue
    (`_evict_autoplay_song`). Geladen wird im Downloader.
  - **`cogs/music_dm_resume.py`** — `DmResumeMixin`: hält die Musik während der Sprachausgabe der DM-Bridge an und setzt sie
    nach `DM_RESUME_SECONDS` Ruhe fort (`dm_speech_begin`/`dm_speech_end`, `_dm_hold`) → [ADR 0016](adr/0016-musik-nach-dm-sprachausgabe-fortsetzen.md)
  - **`cogs/music_voice_ui.py`** — `VoiceLifecycleMixin`: Auto-/Idle-Leave, `_voice_watchdog` (auch toter
    Voice-Poller), Voice-Reparatur nach Gateway-Abbruch (`on_socket_raw_receive`/`on_disconnect`/`on_resumed`/
    `on_ready` → `_heal_voice`/`_heal_one`, `GATEWAY_ZOMBIE_SECONDS`, danach Chat-Hinweis `status.voice_rebuilt(_track)`) →
    [voice-connection.md](architecture/voice-connection.md);
    `PlaybackUiMixin`: Fortschrittsbalken, Pause-Uhr (`_elapsed_seconds`), `_retire_np_message`.
  - **`cogs/music_voice_guard.py`** — `VoiceGuardMixin`: Move-/Rauswurf-Schutz (nur der Owner darf verschieben oder rauswerfen, Audit-Log entscheidet)
    → [voice-connection.md](architecture/voice-connection.md)
  - **`cogs/music_radio.py`** — `RadioMixin`: internet-radio streaming (`_play_radio_stream`, reconnect,
    `!radio`), `RADIO_STATIONS_FILE`
  - **`cogs/music_stats.py`** — `StatsMixin`: `!score` (play counts), `!stats` (process metrics)
  - **`cogs/music_queue_io.py`** — `QueuePersistenceMixin`: `!saveq`/`!loadq`/`!loadq last`/`!lists`, `PLAYLISTS_DIR`;
    außerdem `_write_last_queue` (der `last_queue.json`-Write nach jedem Track, läuft im Player-Thread)
  - **`cogs/music_favorites.py`** — `FavoritesMixin`: gemeinsame Favoritenliste des Servers (`!fav`, `!favs [play | remove <n>]`,
    ⭐ auf der Karte), `data/favorites.json` im saveq-Format; geladen in `__init__`, Writes per `to_thread` unter einem `asyncio.Lock`
  - **`cogs/music_playlists.py`** — `PlaylistMixin`: `!playlist`/`!pl` (Gruppe) auf dem saveq-Format in `PLAYLISTS_DIR`;
    `!saveq` (über `pl_op_save_queue`)/`!loadq`/`!lists` bleiben daneben. Kern sind die `pl_op_*`-Methoden (speichern, Titel hinzufügen/entfernen,
    umbenennen, löschen): Lesen-Ändern-Schreiben unter `_playlist_lock`, Datei-I/O per `to_thread`, Rückgabe = Meldungstext,
    Fehlschlag = `PlaylistError`. Sonderlisten: `favs` (Favoriten, bearbeitbar) und `last` (letzte Session, nur abspielbar);
    diese Namen und die Unterbefehle sind als Playlist-Name gesperrt (`RESERVED_NAMES`). `_pl_start`: `play`/`shuffle`
    ersetzen die Queue und starten über `_advance_to_front` (wie `!now`, daher `REQUIRE_SAME_VOICE`), `queue` hängt an wie
    `!loadq`. `rename`/`delete` hängen an `ADMIN_ROLE_ID`. `_pl_split` trennt `<name> <rest>` am längsten vorhandenen Namen
    (Namen dürfen Leerzeichen enthalten).
- **`cogs/downloader.py`** — `Downloader` (`self.dl`), zusammengesetzt aus den fünf Mixins darunter. Selbst enthält
  die Datei nur noch `resolve_track()` mit seinen vier Phasen: `_resolve_metadata` → `_adopt_inflight` →
  `_clear_corpse` → `_acquire_file`. Re-exportiert nur gelesene Konstanten (`CACHE_TTL`, `METADATA_CACHE_FILE`,
  `PERSISTED_CACHE_FIELDS`, `FAST_PLAYER_CLIENTS`, `PROGRESSIVE_*`); was Tests patchen (`DOWNLOAD_DIR`,
  `DOWNLOADS_MAX_MB`, `YDL_COOKIES_FILE`, `YDL_BROWSER`), steht ausschließlich im Zielmodul.
- **`cogs/downloader_prefetch.py`** — `PrefetchMixin`: `prefetch_next()` (eigener Task je URL, Shield),
  `_prefetch_one`, `prefetch_autoplay()` (Download als eigener Task `_download_autoplay`), `_download_lock()`
  (ein Lock für alle Downloads über `self.ydl`, auch für den Download-Fallback).
- **`cogs/downloader_cleanup.py`** — `DownloadsCleanupMixin`: `cleanup_downloads()` (`DOWNLOADS_MAX_MB`,
  Schutz über `protected_provider`), `_purge_stale_progressive` (Sidecar-Reste beim Start).
- **`cogs/downloader_ydl.py`** — `YdlMixin`: five yt_dlp instances (`ydl`, `search_ydl`, `url_ydl`,
  `playlist_ydl`, `autoplay_ydl` — gebaut von `_build_ydl(kind)`, aufgelöst per `kind` in `extract_info_async`, Cookie-Fallback via
  `enable_cookie_mode` → [ADR 0010](adr/0010-cookielos-zuerst-cookie-fallback.md); cookielos nur YouTube-Client `visionos`
  (`FAST_PLAYER_CLIENTS`, keine `available_at`-Sperre), bei Client-Fehlern ein Zweitversuch mit yt_dlp-Standard →
  [ADR 0013](adr/0013-schneller-youtube-client-visionos.md)), `rebuild()`/`rebuild_async()`. Also defines `DOWNLOAD_DIR`. `_target_path(info)` ist die einzige Stelle, die
  `prepare_filename` auswertet: im mp3-Modus liegt die Datei nach dem Postprocessor als `<name>.mp3` vor, nicht
  unter der Quell-Endung.
- **`cogs/downloader_cache.py`** — `MetadataCacheMixin`: `_url_cache` samt Timestamps (`CACHE_TTL`),
  `_usable_cached_info`, tolerantes Laden und gedebounctes Persistieren nach `metadata_cache.json`
  (`PERSISTED_CACHE_FIELDS` → [ADR 0005](adr/0005-persistenz-debouncing.md)), `_fetch_info`, `_start_resolve`, `warmup`.
- **`cogs/downloader_progressive.py`** — `ProgressiveDownloadMixin` (Basis von `Downloader`): In-Flight-Registry
  `_inflight` („pro URL maximal ein schreibender Download" → [ADR 0002](adr/0002-inflight-registry.md)),
  progressiver Download (`_start_progressive`, `_run_progressive`, `_wait_for_buffer`, `prime_first_hit`) und
  die Konstanten `STREAM_THRESHOLD_SECONDS`/`PROGRESSIVE_*` (von `downloader.py` re-exportiert). Der Zustand
  (`_inflight`, `_progressive`, `_progressive_files`, `_incomplete_files`, `_progressive_blocked`) ist hier deklariert
  und wird von `_init_progressive_state()` angelegt (Aufruf in `Downloader.__init__`). Dazu die gemeinsamen Helfer
  `_settle` (fremden Task abwarten) und `_remove_corpse` (Leiche wegräumen). `_purge_stale_progressive` liegt in
  `downloader_cleanup.py` (braucht `DOWNLOAD_DIR`).
- **`cogs/dm_bridge.py`** — `DMBridge`: aiohttp server (`DM_BRIDGE_HOST`/`DM_BRIDGE_PORT`/`DM_BRIDGE_SECRET`
  in `config.py`) so a separate DM-Bot (AI dungeon master) can make this bot speak. Default `127.0.0.1` +
  empty secret = classic localhost path mode; set host to a LAN/Tailscale IP + a shared `DM_BRIDGE_SECRET` for
  remote mode. `GET /health`, `GET /debug` (nur localhost, Zustands-Schnappschuss → [logging.md](architecture/logging.md)),
  `POST /command` (nur mit `VOICE_CONTROL` und nur `Content-Type: application/json`, sonst 400, → `VoiceListen.handle_text()`), `POST /speak` in **two transport modes**: (1) JSON `{"path", "guild_id"?}` →
  path mode (shared disk, localhost); (2) body with `Content-Type: audio/wav` (or `application/octet-stream`)
  + optional `X-DM-Guild-Id` header → byte mode (WAV bytes written to a `tempfile`, auto-deleted after
  playback). Non-loopback requests must pass the secret in the `X-DM-Secret` header (`_secret_ok` → `hmac.compare_digest`, nur wenn ein Secret gesetzt ist); kaputte Eingaben (kein JSON-Objekt, falsche Feldtypen, unbrauchbare `guild_id`) → 400. Both modes play via
  `FFmpegOpusAudio` (same pattern as `_play_radio_stream`). `!dm` shows status. Blocking-`/speak`,
  `bot.dm_speaking` und der bewusst fehlende Rück-Callback → [ADR
  0008](adr/0008-dm-bridge-blocking-speak-ohne-callback.md); Musik danach → [ADR 0016](adr/0016-musik-nach-dm-sprachausgabe-fortsetzen.md).
- **`cogs/voice_listen.py`** — `VoiceListen`: Sprachsteuerung, `handle_text()` als gemeinsamer Eingang
  (DM-Bot-`/command` + eigenes Zuhören), `!listen on|off`, von selbst an beim Betreten (`VOICE_AUTO_LISTEN`);
  **`views/listen_view.py`** — `ListenView`: 🎙️-Knopf an der `!listen`-Nachricht; **`cogs/voice_sink.py`** — `SpeechSink`
  (Entschlüsselung, Dekodierung), einzige Datei mit `voice_recv`-Import auf Modulebene. Dazu `utils/nl_parser.py` (Weckwort + Intents), `utils/pcm.py`
  (48k-Stereo → 16k-Mono), `utils/speech_buffer.py` (`SpeakerBuffers`), `utils/stt.py` (faster-whisper) →
  [sprachsteuerung.md](architecture/sprachsteuerung.md).
- **`utils/paths.py`** — `DATA_DIR` (`data/`: `downloads/`, `playlists/`, `last_queue.json`, `metadata_cache.json`,
  `play_counts.json`, `favorites.json`, optional `online_messages.txt`) und `LOG_DIR` (`logs/`), beide relativ zum Arbeitsverzeichnis (Multi-Bot-Instanzen trennen sich
  über das cwd); `migrate_legacy_layout()` zieht beim Start einmalig um, was noch im alten Layout direkt im
  Arbeitsverzeichnis liegt (`main.py`, vor allen anderen Imports), ohne Vorhandenes zu überschreiben.
  `radio_stations.json` bleibt im Root (versionierte Senderliste) → [ADR 0014](adr/0014-laufzeitdaten-data-und-logs.md).
- **`utils/logger.py`** — `logger`, Terminal-Modi (`set_console_mode`, `_ESSENTIAL_TAGS`/`_QUIET_TAGS`),
  `rotate_on_start` (bot.log-Rotation) → [logging.md](architecture/logging.md); **`tools/logsummary.py`** —
  Zeitleiste eines Laufs aus `logs/bot.log` (`--list`, `--session`); **`tools/multi_bots.py`** — mehrere Instanzen parallel, je eigener Ordner `multi_bots/botN/` als cwd, Bridge-Port 8765+N → [multi-bots.md](multi-bots.md); **`utils/env_check.py`** — `missing_env_keys()`
  gegen `.env.example`, Startzeile `[Config]` in `setup_hook`.
- **`utils/checks.py`** (`require_same_voice`/`check_same_voice`/`check_same_voice_interaction`, `require_admin`/`check_admin`/`check_admin_interaction`, Kerne ohne Meldung: `same_voice_allowed`/`admin_allowed`), **`utils/url_check.py`** (`check_url`) →
  [security.md](architecture/security.md); **`utils/files.py`** (`safe_unlink`, `drain_pending_deletes`, `atomic_write_text`), **`utils/tasks.py`** (`spawn` – Hintergrund-Tasks mit gehaltener Referenz und Fehler-Log; `run_on_loop` – Übergabe aus dem Player-Thread an den Event-Loop mit `LOOP_HANDOFF_TIMEOUT`),
  **`utils/text.py`** (`normalize_title`/`parse_time`/`progress_bar`/`link_label` — Kartentitel als Link ohne Emojis, [ADR 0012](adr/0012-now-playing-karte-components-v2.md);
  `clean_title` — entfernt YouTube-Beiwerk wie „(Official Video)“, „[HD]“, „| Official“ aus dem Titel, lässt Live/Remix/feat. stehen. Angewendet an jedem
  Eintrittspunkt eines yt_dlp-Titels (`!p`/`!next`/`!now`, Suche samt Alternativen, Autoplay, `_Resolution.result()`, `!loadq`, Favoriten-Laden) –
  Queue, `current_track`, Karte, Favoriten und Statistik sehen nur den bereinigten Titel; Logs, Metadaten-Cache und Dateinamen behalten den Roh-Titel),
  **`utils/i18n.py`** (`t()`).
- **`utils/ffmpeg.py`** — zustandslos: `ffmpeg_header_opts`/`stderr_tail`/`classify_ffmpeg_error`/`stream_wait_seconds`
  (Wartezeit bis `available_at` einer YouTube-Stream-URL, sonst 403); `music.py`
  spiegelt sie (plus `utils/text.progress_bar`) als Klassen-Aliase `_ffmpeg_header_opts`/`_stderr_tail`/
  `_classify_ffmpeg_error`/`_progress_bar`, damit bestehende Aufrufer und Tests unverändert bleiben.
- **`utils/voice.py`** — `stop_playback`, `PlayerToken`, `start_clock_at_first_packet`, `connect_voice`/`move_voice`/`disconnect_voice`
  (einzige Wege für Verbindungsauf-/-abbau und Channel-Wechsel; merken bzw. vergessen den gewollten Channel, `intended_channel_id` →
  [voice-connection.md](architecture/voice-connection.md)), `voice_client_cls` (Klassenwahl per `.env`,
  `SafeVoiceRecvClient`), `dead_voice_poller`; **`utils/diagnostics.py`** — `snapshot()` für `GET /debug`.
- **`utils/autoplay.py`** — zustandslose Autoplay-Kandidatenauswahl (→ [autoplay-radio.md](architecture/autoplay-radio.md));
  **`utils/ytdlp_update.py`** — `check_ytdlp_update()`, einmaliger PyPI-Vergleich nach `on_ready`.
- **`utils/shutdown.py`** — `install_sigint_handler(bot)`, in `main.py` vor `bot.run()` registriert: Strg+C im
  Terminal ist zweistufig. 1× fragt nur nach (Fenster `CONFIRM_WINDOW` = 5 s, danach meldet ein
  `loop.call_later`-Timer „Abbruch“ und entschärft), 2× fährt geordnet über `bot.close()` herunter (entlädt
  alle Cogs → `cog_unload` flusht Scores/Cache und stoppt die DM-Bridge, danach Voice-Disconnect; vorher
  `_stopped_by_user = True` wie bei `!restart`), 3× bricht mit `os._exit(0)` hart ab. Ohne laufenden Loop
  (Strg+C während des Starts) fällt der Handler auf `KeyboardInterrupt` zurück. Ein Fehler in `close()` wird
  geloggt und beendet den Prozess mit Code 1, statt still im Task zu verschwinden; `main.py` protokolliert
  nach `bot.run()` `[Shutdown] Bot beendet.` — fehlt die Zeile, hing das Herunterfahren. Deshalb startet
  `start.bat` den Bot per `start` in einem **eigenen** Konsolenfenster: in einer Batch-Datei würde cmd.exe
  jedes Strg+C abfangen und `Terminate batch job (Y/N)?` fragen. Das Fenster startet minimiert und ohne
  Fokus (`start /min`, bei `!restart` `_background_startupinfo()` in `cogs/basic.py`). `_enable_ctrl_c()` hebt unter
  Windows ein vom startenden Programm geerbtes „Strg+C ignorieren“ auf — sonst kommt der Tastendruck nie an.
- **`utils/link_play.py`** — `bare_youtube_link()`: besteht eine Nachricht im Kanal `LINK_CHANNEL_ID` (leer = `ONLINE_CHANNEL_ID`,
  0 = aus) nur aus einem YouTube-Video-Link, macht `on_message` in `main.py` daraus `!p <watch-URL>`. `&list=…` fällt weg
  (ein Mix-Link spielt nur den Song), Playlist-Links gehen weiter über `!p`. `without_mix()` macht dasselbe für Mix-Links
  (`list=RD…`, außer den festen `RDCLAK…`-Playlists) hinter `!p`: ein Mix ist endlos und lief in den Timeout. Andere
  Playlists liest `playlist_ydl` nur bis `PLAYLIST_LIMIT` + 1 (`cogs/downloader_ydl.py`).
- **`utils/online_notice.py`** — `announce_online(bot, channel_id)`: schreibt nach dem Start einmal stumm
  (`silent=True`) in den Kanal `ONLINE_CHANNEL_ID` (Default leer = aus) — einen zufälligen Spruch aus
  `data/online_messages.txt` (eine Zeile = ein Spruch, per `to_thread` gelesen), ohne Datei `status.online`. Hintergrund-Task aus dem ersten
  `on_ready` in `main.py` (Reconnects lösen ihn nicht erneut aus); fehlender Kanal oder fehlende Rechte
  enden als `[INIT]`-Warnung, der Start läuft weiter.
- **`utils/auto_join.py`** — `join_owner(bot)`: geht nach dem Start in den Voice-Channel, in dem der Bot-Owner sitzt
  (`AUTO_JOIN_OWNER`, Default aus). Ebenfalls Hintergrund-Task aus dem ersten `on_ready`; sitzt der Owner nirgends,
  bleibt der Bot draußen, ein gescheiterter Beitritt endet als `[Auto-Join]`-Warnung. `tools/multi_bots.py` schaltet
  es für seine Instanzen ab.
- **`views/music_controls.py`** — `MusicControlView`: die Now-Playing-Karte als Components-V2-Layout
  ([ADR 0012](adr/0012-now-playing-karte-components-v2.md)) mit ❌ oben rechts (= `!clear`) und der Zeile
  Zurück / Pause-Fortsetzen (ein Umschalt-Button) / Skip / Autoplay / Loop, darunter 🎙️ Zuhören (nur mit `VOICE_CONTROL`), ⭐ rechts neben der Dauer-Zeile (Favorit: ☆ = nicht drin, ⭐ = drin, Button immer grau); Buttons spiegeln den Zustand
  (`sync_state()`), jeder prüft `REQUIRE_SAME_VOICE`. `np_heading(title, info)` baut die Titelzeile
  (Künstler/Titel gedreht, Uploader, Link ohne Emojis). `UndoClearView`: Rückgängig-Button unter der
  Geleert-Meldung (30 s). Only current song
  keeps its card — previous ones go through `_retire_np_message` (→ Textzeile `🎶 Titel` via `retired_card()`; a card skipped via `!s`/⏭ is deleted instead, the last card stays until the next song after the queue runs out).
  Fortsetzen: (1) paused →
  resume, (2) queue has songs → `play_next`, (3) queue empty → Song dieser Karte vorne einreihen, (4) autoplay
  on → `autoplay()`. Pause/Fortsetzen, Autoplay und Loop quittieren stumm (`_push_state`: Karten-Edit als
  Antwort, sonst `defer()`) — der Zustand steht an den Buttons. `SearchAutoplayView`: first
  search result plays immediately, alternatives as buttons (30 s timeout). Stale-Buttons-Fallback nach
  Neustart (`custom_id`-Schema, `StaleControlsFallback`-DynamicItem) → [ADR
  0006](adr/0006-stale-buttons-dynamicitem.md).
- **`views/playlist_view.py`** — `PlaylistView`: das `!pl`-Menü, zwei Ebenen in einer Nachricht. Übersicht = Auswahlmenü
  aller Listen + „Queue speichern"/„YouTube-Import"; Detail = Titelliste zum Blättern + Abspielen/Einreihen/Gemischt,
  Titel-Auswahl mit „Titel entfernen", „Laufender Song", „Song hinzufügen", Umbenennen, Löschen (zweiter Klick bestätigt),
  Zurück. Keine eigene Logik: Wiedergabe-Aktionen, Song-Suche und Import laufen als `!pl …`-Befehl im Namen des Klickenden
  (`_run_command`, derselbe Weg wie in `help_view.py`), der Rest über `pl_op_*` mit ephemerer Rückmeldung (Löschen und
  Umbenennen öffentlich). Nach jeder Aktion `_reload()` von der Platte – die Ansicht ist ein Schnappschuss.
- **`views/queue_view.py`** — `QueueView`: paginated queue text list with Prev/Next buttons; receives
  `queue_snapshot`, `current_track`, `loop_mode`, `autoplay_next_title` at construction. Footer summiert Dauern **nur aus dem
  Metadaten-Cache** (kein yt_dlp-Lookup); fehlen welche → `≥ Summe (n ohne Angabe)` als Untergrenze. Mit `music_cog`
  zusätzlich ein Auswahlmenü pro Seite (höchstens 25 Songs, Discord-Limit) samt „Entfernen"/„Als Nächstes"; die
  Ansicht ist ein Schnappschuss, jede Aktion sucht den Song in der echten Queue (`_find_live`) und lädt neu (`_queue_snapshot`).


## Key Bot Commands

Full list via `!help`. Non-obvious:

- **`!loop`** — cycles `loop_mode`: `None` → `"song"` → `"queue"` → `None`; handled in `after_playing`
- **`!now <n>`** — integer argument moves queue entry at position `n` to front and skips current song;
  non-integer falls through to search/URL logic
- **`!text`** — lyrics via lyrics.ovh, parses "Artist - Title" from YouTube title
