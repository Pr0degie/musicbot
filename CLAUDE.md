# CLAUDE.md

Setup → `README.md`/`install.bat`, Cookies → `SETUP.md` (je `*_DE.md`). Tests `pytest` (dev deps
`requirements-dev.txt`), Lint `ruff check .` (nur E/F/W, Config `pyproject.toml`). Start `start.bat` bzw.
`python main.py`. **Zielplattform Windows nativ**, Linux/macOS bleibt lauffähig → [ADR 0003](docs/adr/0003-windows-native-zielplattform.md).

## Fehlersuche — zuerst das, nicht bot.log greppen

1. `curl http://127.0.0.1:8765/debug` — Live-Zustand (Voice-Client lebt? `poller_dead`, Gateway-Stille, Track, Queue).
2. `python tools/logsummary.py` — letzter Lauf als Zeitleiste; `logs/bot.log.1` = vorheriger Lauf, `--list` alle.
3. Hänger: `py-spy dump --pid <pid>`. Details → [logging.md](docs/architecture/logging.md) → *Fehlersuche*.
4. Der Bot läuft aus `venv\` — Pakete dort prüfen (`venv/Scripts/python.exe -m pip list`), nicht im globalen Python.
   „Spielt, grüner Ring, kein Ton" bei gesundem `/debug` = `davey`-Version → [ADR 0015](docs/adr/0015-davey-unter-0-2-gepinnt.md).

## Invarianten — niemals brechen

- Queue = 2-Tupel `(url, title)`, `current_track` = 3-Tupel; beim Re-Add `url, title, *_ = self.current_track`.
- Kein nacktes `unlink`/`os.remove` in `cogs/` → `utils/files.safe_unlink` ([ADR 0003](docs/adr/0003-windows-native-zielplattform.md)).
- Pro URL ein schreibender Download; lebendig/tot entscheidet nur die `_inflight`-Registry (Einzel-Task, Shield,
  Deregistrierung nach Thread-Ende, `cogs/downloader_progressive.py`), wachsende Datei nie unlinken → [ADR 0002](docs/adr/0002-inflight-registry.md).
- Musik-`vc.stop()` nur via `_stop_for_advance()` ([ADR 0001](docs/adr/0001-progressiver-download-statt-cdn-stream.md));
  jeder Wiedergabe-Stopp über `utils/voice.stop_playback()` (erzwingt `tests/test_no_raw_vc_stop.py`).
- Verbindungsauf-/-abbau und Channel-Wechsel nur über `utils/voice.connect_voice()`/`disconnect_voice()`/`move_voice()`
  (merken den gewollten Channel für den Move-Schutz, erzwingt `tests/test_voice_guard_move.py`; Klasse nur beim connect setzbar; mit eigenem
  Zuhören `SafeVoiceRecvClient`, fixt den voice_recv-Crash beim Channel-Verlassen) → [ADR 0011](docs/adr/0011-sprachsteuerung-ein-parser-zwei-eingaenge.md).
- Gesprochene Befehle nur durch `VoiceListen.handle_text()`; synthetische Message statt `ctx.invoke`, `ctx.author`
  echtes `Member`; DM-Bot im Channel → kein eigenes Sprachmodell → [ADR 0011](docs/adr/0011-sprachsteuerung-ein-parser-zwei-eingaenge.md).
- Sprachempfang: `SpeechSink` bleibt bei `wants_opus() = True` und entschlüsselt (DAVE) + dekodiert selbst – sonst beendet das
  erste unlesbare Paket den Empfang; aus `write()` darf nie eine Exception hinaus. Gespräche ohne Weckwort nie im Wortlaut
  loggen (nur bei `!debug on`) → [sprachsteuerung.md](docs/architecture/sprachsteuerung.md).
- Track-Ende (`_on_track_end`): Marker-Reset **nach** dem Progressive-Resume-Schritt → [playback.md](docs/architecture/playback.md).
- Track-Zustand komplett vor `vc.play()`, nach jedem Post-Play-await `_track_generation` prüfen → [ADR 0007](docs/adr/0007-track-zustand-vor-play-generationszaehler.md).
- Musik während und nach `/speak`: nur `cogs/music_dm_resume.py` hält an und setzt fort (`_dm_hold` sperrt `play_next`); `/speak`
  blockiert unverändert, das Fortsetzen startet erst nach der Antwort → [ADR 0016](docs/adr/0016-musik-nach-dm-sprachausgabe-fortsetzen.md).
- Wachsende Dateien transkodieren, nie `codec=copy` → [ADR 0001](docs/adr/0001-progressiver-download-statt-cdn-stream.md).
- Now-Playing-Karte nur beim aktuellen Song; Altes via `_retire_np_message` zur Textzeile (übersprungene Karte
  `_skipped_np_msg` wird dort gelöscht), nie leer editieren. Karte ist
  Components V2: nie `content=`/`embed=`/`view=None`, Rückbau nur über `retired_card()`; Karte nur editieren, solange sie
  die aktive ist (`_push_state`) → [ADR 0012](docs/adr/0012-now-playing-karte-components-v2.md), [playback.md](docs/architecture/playback.md).
- `StaleControlsFallback`: Abgrenzung nur über den Template-Regex (BOOT_ID-Lookahead) → [ADR 0006](docs/adr/0006-stale-buttons-dynamicitem.md).
- Neue `t()`-Keys in **beiden** `locales/*.json` (erzwingt `tests/test_i18n_keys.py`).
- Logging: nie `logging.basicConfig()`; `logger` aus `utils.logger`; `bot.log` immer vollständig (gewollte Ausnahme: `packets were lost`, `_LostPacketsFilter`), Terminal filtert
  per `[Tag]` — neuer INFO-Tag in genau eine von `_ESSENTIAL_TAGS`/`_QUIET_TAGS` → [logging.md](docs/architecture/logging.md).
- Security-Flags defaulten auf Altverhalten, Owner immer durch → [ADR 0004](docs/adr/0004-security-flags-default-altverhalten.md).
- Kein blockierendes I/O im Event-Loop (auch GPU: `asyncio.to_thread`), wiederkehrende Writes gedebounct → [ADR 0005](docs/adr/0005-persistenz-debouncing.md).
- yt_dlp nicht thread-safe: jeder Download über `self.ydl` (Queue-/Autoplay-Prefetch, Download-Fallback) läuft unter `dl._download_lock()` → [playback.md](docs/architecture/playback.md).
- yt_dlp cookielos zuerst; Extraktion nur über `dl.extract_info_async(query, kind)` → [ADR 0010](docs/adr/0010-cookielos-zuerst-cookie-fallback.md);
  Instanzen nur über `_build_ydl()` (setzt den schnellen Client `visionos`) → [ADR 0013](docs/adr/0013-schneller-youtube-client-visionos.md).
- Laufzeitdaten nur unter `utils/paths.DATA_DIR`/`LOG_DIR` (`data/`, `logs/`), relativ zum Arbeitsverzeichnis, nie zu
  `__file__` (`tools/multi_bots.py` trennt Instanzen über das cwd); `radio_stations.json` bleibt im Root → [ADR 0014](docs/adr/0014-laufzeitdaten-data-und-logs.md).
- yt_dlp-Titel (`info`/`entry["title"]`) nur durch `utils/text.clean_title()` in Queue/Meldungen – Titel werden per `==`
  verglichen (Alternativ-Buttons, Duplikat-Warnung), ein Roh-Titel daneben bricht das (`tests/test_clean_title.py`).
- `davey` bleibt in `requirements.txt` unter 0.2 gepinnt, bis discord.py 0.2 unterstützt → [ADR 0015](docs/adr/0015-davey-unter-0-2-gepinnt.md).
- Playlist-Dateien ändern nur die `pl_op_*`-Methoden (`cogs/music_playlists.py`, unter `_playlist_lock`); das `!pl`-Menü
  startet Wiedergabe nie selbst, sondern führt `!pl play|shuffle|queue` als Klicker aus → [architecture.md](docs/architecture.md).
- Zieldatei eines Tracks nur über `dl._target_path(info)`, nie direkt `prepare_filename` (im mp3-Modus heißt die Datei `<name>.mp3`).

## Landkarte

Modul-Übersicht und Themen-Dateien → [`docs/architecture.md`](docs/architecture.md) (Index), Entscheidungen →
[`docs/adr/`](docs/adr/README.md), manuelle Tests → [`docs/smoke-checklist.md`](docs/smoke-checklist.md),
[`docs/sprachsteuerung-testen.md`](docs/sprachsteuerung-testen.md), offene Befunde aus dem Audit vom 23.12.2026 →
[`docs/audit-2026-12-23.md`](docs/audit-2026-12-23.md). Größte Dateien: `cogs/downloader.py`
(`resolve_track`-Phasen) + Mixins `downloader_ydl.py` (yt_dlp-Instanzen, Cookies, Extraktion) /
`downloader_cache.py` (Metadaten-Cache) / `downloader_prefetch.py` / `downloader_cleanup.py` /
`downloader_progressive.py` (In-Flight-Registry, progressiver Download), `cogs/music.py` + Mixins `music_playback.py`
(`play_next`-Kern, erbt `music_track_end.py` / `music_enqueue.py` / `music_prefetch.py` / `music_dm_resume.py`) / `music_voice_ui.py`
(Voice-Lifecycle, Reparatur, Watchdog) / `music_voice_guard.py` (Move-Schutz) / `music_radio.py` / `music_stats.py` / `music_queue_io.py` / `music_favorites.py` / `music_playlists.py` (`!pl`, Menü in `views/playlist_view.py`) → [ADR 0009](docs/adr/0009-music-cog-mixin-zerlegung.md).
`cogs/dm_bridge.py` = HTTP-Server für den DM-Bot (`/speak`, `/command`, `/health`, `/debug`) → [ADR 0008](docs/adr/0008-dm-bridge-blocking-speak-ohne-callback.md).
