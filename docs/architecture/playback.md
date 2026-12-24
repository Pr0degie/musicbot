# Wiedergabe, Queue & Download

[← Architektur-Übersicht](../architecture.md)

## Music Playback Flow

`play_next` ist ein Orchestrator in `PlaybackMixin` (`cogs/music_playback.py`) und delegiert an
Untermethoden → [ADR 0009](../adr/0009-music-cog-mixin-zerlegung.md): `_handle_queue_empty` (Leere-Queue-Fall
+ Autoplay-Handoff), `_build_audio_source` (FFmpeg-Options + stderr-Temp + Source, synchron),
`_snapshot_track_state` (Track-Zustand vor `vc.play()`, synchron), `_make_after_playing(run)` (baut den
`after_playing`-Callback zum Wertobjekt `TrackRun`; liegt mit `_on_track_end` in `TrackEndMixin`,
`cogs/music_track_end.py`; die Übergabe an den Loop macht `utils.tasks.run_on_loop`), `_build_np_view` (Now-Playing-Karte als Components-V2-Layout, synchron), `_schedule_background_work`
(Wartung alle 50 Songs, Prefetch, Autoplay-Prefetch, synchron) und `_skip_broken_track` (Fehlerpfad:
merken, melden, nächsten Track anstoßen). Alle Generationschecks bleiben im Orchestrator.

1. `after` callback (aus `_make_after_playing`) runs in discord.py's player thread and only hands over: the
   logic (`_on_track_end`) runs on the event loop and uses `run_coroutine_threadsafe()` to call `play_next`. Errors
   skip via `asyncio.create_task()` — not direct recursion (avoids stack overflow on many bad URLs).
   `_on_track_end` läuft in fester Reihenfolge: `_log_early_death` → `_resume_growing_file` →
   `_retry_dead_stream` → `_clear_markers_after_clean_end` → `_snapshot_queue` → `_requeue_for_loop` →
   `_start_next`.
2. `data/last_queue.json` written after each track (`_write_last_queue` in `cogs/music_queue_io.py`, im
   Player-Thread) — intentionally not reloaded on startup.
3. Queue empty → `play_next` delegiert an `_handle_queue_empty`: sets `is_playing = False`, saves
   `current_track` → `last_played`, clears `current_track`, triggers autoplay if enabled. Bot stays in voice
   channel (but see idle-leave below).

**Race-Schutz & Stream-Retry:** `play_next` setzt den Track-Zustand synchron in `_snapshot_track_state` vor
`vc.play()` und prüft danach nach jedem Post-Play-await (im Orchestrator, nicht in den Untermethoden) den
Generationszähler `_track_generation` → [ADR 0007](../adr/0007-track-zustand-vor-play-generationszaehler.md).
FFmpeg-stderr läuft in eine Temp-Datei; der `after_playing`-Callback (gebaut von `_make_after_playing`) loggt
bei Fehler/Kurzläufer (<2 s) die letzten 20 Zeilen und klassifiziert sie (`_classify_ffmpeg_error`: `input`
vs. `filter`). Vor jedem Stream-Start wartet `play_next` bis zum `available_at` des Info-Dicts
(`utils/ffmpeg.stream_wait_seconds`, max. 15 s): TV-Client-URLs von YouTube (`c=TVHTML5`) liefern vorher 403,
yt_dlps Downloader wartet das selbst ab, FFmpeg nicht (am 21.11.2026 reproduziert: sofort 403, nach ~4 s 200).
Stream-Track <1 s + Input-Fehler (z. B. 403 vom CDN) → genau **ein** Retry mit frischer URL
(`_stream_retry_url`, `dl.invalidate()`), kein doppelter Play-Count; schlägt auch der fehl, folgt **ein**
letzter Anlauf als lokaler Download (`_force_download_url` → `resolve_track(force_download=True)`;
yt_dlp-eigener HTTP-Client, den CDN-403s gegen FFmpeg nicht treffen; Meldung
`error.stream_download_fallback`). Liefert der Fallback keine Datei (>20-min-Tracks werden nie
heruntergeladen) oder stirbt auch die Datei sofort → Aufgeben mit `error.stream_giveup`. Ein gewollter Abbruch
(Skip, `!eq`, `!seek`, `!stop`, `!clear`) löst nichts davon aus, auch wenn FFmpeg beim Beenden eine
Fehlerzeile hinterlässt. Ein gewollter Neustart desselben Tracks (`!seek`, `!eq` mitten im Song,
Voice-Reparatur) ist derselbe Hördurchgang und zählt nicht erneut für `!score`: der Aufrufer setzt
`_restart_url`, `play_next` konsumiert die Markierung beim Entnehmen aus der Queue (`_take_restart`, One-Shot,
an die URL gebunden wie der Seek-Offset) und gibt sie als `count_play=False` an `_snapshot_track_state`. Alle
Retry-/Resume-Marker (`_stream_retry_url`, `_force_download_url`, `_progressive_resume_url`/`-count`) leben
bis zum normalen Track-Ende bzw. Trackwechsel; der Marker-Reset läuft **nach** dem Progressive-Resume-Block
(in `_on_track_end`: `_resume_growing_file` vor `_clear_markers_after_clean_end`; sonst griffe dessen Kappe nie). Diese Kaskade ist heute nur noch Fallback — Primärpfad für ungecachte kurze
Tracks ist der progressive Download → [ADR 0001](../adr/0001-progressiver-download-statt-cdn-stream.md). Der
Stream-Pfad reicht `info["http_headers"]` via `-headers` an FFmpeg durch.

**Unterbrechung durch die DM-Bridge** ([ADR 0016](../adr/0016-musik-nach-dm-sprachausgabe-fortsetzen.md), `cogs/music_dm_resume.py`):
`/speak` ruft `dm_speech_begin(vc)`: der laufende Song wandert mit seiner Hörposition vorn in die Queue
(`_dm_positions`, gebunden an das Eintrags-Tupel), ein Sender wird gemerkt. Solange `dm_speaking` oder `_dm_hold`
gesetzt ist, steigt `play_next` aus und setzt `is_playing` zurück. `dm_speech_end()` startet die Ruhezeit
(`DM_RESUME_SECONDS`), danach setzt `_resume_after_dm` fort. Pausiertes bleibt pausiert; `!stop`/`!x`/`!clear` sagen
das Fortsetzen ab. `/debug` zeigt den Wartezustand als `music_held`.

**Now-Playing-Karte** ([ADR 0012](../adr/0012-now-playing-karte-components-v2.md)): Die Karte ist ein Components-V2-Layout (`MusicControlView`, `views/music_controls.py`): Titel + Fortschrittsbalken mit grauem ❌-Button oben rechts (= `!clear`, gemeinsamer Kern `_clear_all`), darunter bei YouTube das Video-Thumbnail als kompaktes Galeriebild (320×180, `compact_card_image`), dann Details + „Als Nächstes" (ohne YouTube-Bild mit kleinem Thumbnail rechts), rechts neben der Dauer-Zeile der Stern für die gemeinsame Favoritenliste (bei kleinem Thumbnail in eigener Reihe darüber; ☆ = kein Favorit, ⭐ = Favorit, Button immer grau, `FavoritesMixin`) und die Button-Zeile (Zurück, Pause/Fortsetzen als ein Umschalt-Button, Skip, Autoplay, Loop), mit `VOICE_CONTROL` darunter in eigener Reihe 🎙️ Zuhören (→ [sprachsteuerung.md](sprachsteuerung.md)). Zurück ist fest rot, die übrigen Buttons spiegeln den Zustand (Pause blau ↔ Fortsetzen grün, Autoplay rot = an, Loop grün = an); Pause/Fortsetzen, Autoplay und Loop quittieren deshalb stumm, ohne ephemere Meldung: `view.sync_state()` gleicht sie samt „Als Nächstes" an den Cog an und meldet, ob sich etwas geändert hat — der `_progress_loop` schickt die Karte dann mit, ein Klick zieht sie über `_push_state` sofort nach (nur wenn die Nachricht noch die aktive Karte ist, sonst würde eine zurückgebaute Karte wiederbelebt). Ist die Karte älter als ~1 h (lange Pause, Song über eine Stunde), drosselt Discord Edits in einem engeren Bucket — der `_progress_loop` zieht den Balken dann nur noch alle `NP_OLD_CARD_EDIT_INTERVAL` (15 s) nach, Zustandswechsel gehen weiter sofort durch. Auch Skip (`!s`, ⏭) quittiert stumm — die neue Karte ist Rückmeldung genug. `!clear`/❌ liefern über `_clear_all` einen Snapshot; die Geleert-Meldung trägt 30 s einen Rückgängig-Button (`UndoClearView` → `_restore_cleared`). „Zurück" reiht über `_queue_previous` den vorherigen Song vor den laufenden und stoppt; den Start übernimmt `after_playing`. `last_played` ist eine Property über einen Verlauf (`_play_history`, max. 25): Zuweisen legt einen Track oben drauf (nicht doppelt), `None` nimmt den obersten weg — so geht jeder weitere Klick einen Song weiter zurück, statt zwischen zwei Songs zu pendeln. Ein Embed kann keinen Button tragen, deshalb V2 — mit der Folge, dass die Nachricht nie `content`/`embed` bekommt und das V2-Flag nicht mehr entfernbar ist: Live-Edits gehen über `view.set_body()` + `msg.edit(view=view)`, der Rückbau über `retired_card(title)`. Karte samt Buttons gibt es **nur für den aktuellen Song**. Jede Nachricht, die ein
Track hinterlässt, geht durch `_retire_np_message(msg, title)` (`PlaybackUiMixin`) und wird zur Textzeile `🎶
Titel` — beim Trackwechsel, bei der Radio-Übernahme, nach `!clear`/❌ **sofort** (`_retire_active_card`; ein Sender
endet nach `!clear` ohne Queue-Ende-Pfad, ein pausierter Song wird von `_clear_all` mit beendet), beim natürlichen
Queue-Ende erst mit dem nächsten Song (die Karte bleibt samt Buttons stehen, `_handle_queue_empty` setzt den Balken
per `_finalize_progress_bar` auf 100 % und übergibt sie an `_ended_np`), und bei der 429-Abschaltung
(`_disable_np_edits` übergibt die Nachricht an `_ended_np`, statt sie zu vergessen; der nächste Track baut sie
zurück). Zwei Fallstricke, die dabei je eine Karte für immer stehen ließen: `now_playing_msg` und `_ended_np`
können **gleichzeitig** belegt sein (beide zurückbauen, nicht `elif`), und der Inhalt darf nie leer werden — eine Nachricht ohne Text, Embed,
Komponenten und Anhang lehnt Discord mit 400 ab (bei V2 also nie `view=None`), der Rückbau schlägt still fehl. Der Titel dafür steht in `_np_title` (mit
der Karte gesetzt), nicht in `last_played`/`prev_track`, die zum Rückbauzeitpunkt schon geleert sein können.
Ausnahme Skip: `!s`/⏭ merken die laufende Karte in `_skipped_np_msg`, und `_retire_np_message` **löscht** genau diese
Nachricht, statt sie zur Textzeile zu machen (Löschen gescheitert → Textzeile). Ein Loop-„Song“ behält seine Karte
und hebt die Markierung auf (`_reset_card_for_loop_repeat`).

Background tasks: `prefetch_task` downloads the next two queued songs sequentially (`_prefetch_next(0)` then
`_prefetch_next(1)` — sequential because yt_dlp is not thread-safe); `_autoplay_prefetch_task` searches +
downloads next autoplay song while current plays (gestartet beim Trackstart und, wenn Autoplay mitten im Song
eingeschaltet wird, sofort über `_kick_autoplay_prefetch`).

`_url_cache` on `self.dl`: URL → yt_dlp info-dict. All three callers cache the **full** info-dict (with `ext`,
`webpage_url`) so `prepare_filename()` works. `autoplay_ydl` yields shallow playlist entries;
`prefetch_autoplay()` upgrades via `ydl.extract_info(url, download=True)`. `update_ydl()` keeps only entries
still in queue/`current_track`; `clear()` wipes entirely (`clear_cache()`: Einträge, Timestamps und per
Dirty-Flag beim nächsten Flush auch die Datei). Persisted to `data/metadata_cache.json` — survives bot
restarts; persistiert wird ein reduzierter Feldsatz → [ADR 0005](../adr/0005-persistenz-debouncing.md).

**Player-Uhr ab dem ersten Paket:** discord.py startet die Uhr des `AudioPlayer`, bevor FFmpeg etwas liefert. Braucht
FFmpeg bis zum ersten Paket z. B. 0,5–1,3 s (Radiosender, Netz-Streams, Seek), liegt der Player von Beginn an hinter
seinem Zeitplan und schickt diese Zeit an Ton ohne Pause hinterher – der Anfang klingt kurz zu schnell (gemessen am
22.11.2026: 79–117 statt 50 Pakete in der ersten Sekunde eines Senders). `utils/voice.start_clock_at_first_packet(source)`
setzt `_start`/`loops` des Players nach dem ersten `read()` neu (dieselben Zeilen wie discord.pys eigener Reset nach
einem Voice-Reconnect); danach liest der Player wieder direkt. `_build_audio_source` und `_play_radio_stream` wickeln
jede Quelle darin ein, die Sprach-WAVs der DM-Bridge (lokale Dateien, kein Anlauf) nicht. Fehlen die Interna in einer
anderen discord.py-Version, bleibt alles wie bisher (`tests/test_player_clock.py` prüft beides am echten Player).

## Streaming vs. Download

`STREAM_THRESHOLD_SECONDS = 20 * 60` (in `cogs/downloader_progressive.py`, re-exportiert von `downloader.py`).
`resolve_track()` läuft in vier Phasen (`_resolve_metadata` → `_adopt_inflight` → `_clear_corpse` →
`_acquire_file`) und returns a direct CDN URL (`str`, not `Path`) in these cases — **this is intentional, not a
bug**:

- Duration > 20 min → always stream, never download.
- Livestream (`is_live`; yt_dlp liefert dafür `duration=None`) → always stream, never download: ein Download
  liefe endlos. Beide Fälle entscheidet `streams_only(info)` in `cogs/downloader_progressive.py`, für
  `resolve_track`, Prefetch und `prime_first_hit` gleichermaßen.
- File not locally cached **und der progressive Pfad greift nicht** (Gates → [ADR
  0001](../adr/0001-progressiver-download-statt-cdn-stream.md)) → stream; `prefetch_next()` downloads queue
  songs in background.
- Ein adoptierter, noch laufender progressiver Download puffert zu langsam (`_adopt_inflight`), oder eine
  unvollständige Datei (Leiche) lässt sich nicht löschen (`_clear_corpse`) → stream.

Untermethoden der Phasen: `_resolve_metadata` holt die Metadaten über `_metadata_for` (Cache, laufender
Resolve, frisch). `_adopt_inflight` wartet fremde Writer über `_settle` ab und nimmt über `_join_progressive`
am laufenden progressiven Download teil. `_clear_corpse` räumt über `_remove_corpse` auf (teilt sich der
Prefetch). `_acquire_file` nimmt die vorhandene Datei, sonst `_last_resort_download` (nur `force_download`),
`_play_progressive` oder den Stream.

Der progressive Download ist der Primärpfad für ungecachte Tracks ≤ 20 min; Puffer, Gates, Buchhaltung,
Resume, `_stop_for_advance`, Blockliste und Schnellstart → [ADR
0001](../adr/0001-progressiver-download-statt-cdn-stream.md).

**Sofortstart des ersten Treffers:** Läuft gerade nichts, stößt `prime_first_hit()` den progressiven Download
des ersten Suchtreffers (bzw. der `!p <url>`-Eingabe) sofort an — er läuft damit parallel zu den
Discord-Nachrichten statt hinter ihnen; `resolve_track` adoptiert den laufenden Task über die
In-Flight-Registry → [ADR 0010](../adr/0010-cookielos-zuerst-cookie-fallback.md). Dass der Puffer dann nach ~0,5 s
steht, verdankt er dem YouTube-Client `visionos` ohne `available_at`-Sperre → [ADR 0013](../adr/0013-schneller-youtube-client-visionos.md).
Auch davor wartet nichts auf Discord: `!p` startet die yt_dlp-Abfrage (`start_early`) schon vor `_ensure_voice`, also parallel
zum Voice-Handshake, und `_extract_info_or_report` sendet „Suche läuft…" parallel zur Abfrage und löscht es im Hintergrund
(`_BACKGROUND_TASKS`); nur Fehlermeldungen warten die Status-Nachricht ab, damit die Reihenfolge im Channel stimmt.
Suche und Metadaten-Abruf in **einen** yt_dlp-Aufruf zu legen (`ytsearch1` voll) bringt nichts — gemessen gleich schnell,
weil der zweite Request die Video-ID aus dem ersten braucht.

**Prefetch-Kick:** Titel, die mitten im Song eingereiht werden (`!p`/`!next`/`!loadq`), starten via
`_kick_prefetch()` sofort den Vorlade-Task (`_prefetch_upcoming`, von `play_next` wiederverwendet) — sonst
entstünde beim Übergang die volle Extraktions-+Pufferlatenz. Bewusst kein Kick bei `!now` (spielt sofort; ein
Prefetch auf denselben Song würde `resolve_track` auf den kompletten Download warten lassen statt progressiv
zu starten).

**Kein globales Idle-Warten:** `_prefetch_upcoming` gönnt dem progressiven Download des laufenden Songs nur
eine kurze Startphase (`wait_progressive_idle(timeout=15.0)`), dann lädt der Queue-Prefetch sequenziell los.
Das frühere unbegrenzte Warten (bis 300 s) parkte den Task praktisch immer — der laufende Song lädt fast immer
progressiv — und machte alle `_kick_prefetch`-Aufrufe zu No-Ops.

**Queue-Umbau:** `!shuffle`/`!move`/`!remove` und der Alternativ-Button (Queue-Ersatz) rufen
`_restart_prefetch()` — laufenden Sammel-Task canceln (ein bereits schreibender Download-Worker wird adoptiert
und läuft zu Ende → [ADR 0002](../adr/0002-inflight-registry.md), Cancel-Pfad) und neu kicken, weil der alte
Task auf die alte Reihenfolge zielt. `_kick_prefetch` allein wäre wegen seines No-Op-Guards wirkungslos. Die
Sequenzialität der Downloads über die geteilte Haupt-Instanz `self.ydl` (yt_dlp ist nicht thread-safe) sichert
ein Lock (`dl._download_lock()`): Queue-Prefetch (`_prefetch_one`), Autoplay-Download (`_download_autoplay`)
und Download-Fallback (`_last_resort_download`) laufen nie gleichzeitig. Der Fallback wartet deshalb auf einen
gerade laufenden Prefetch-Download eines anderen Songs. Nicht unter dem Lock stehen die Extraktionen
(`extract_info_async`): sie laufen weiterhin parallel zu einem Download auf derselben Instanz.

`play_next` detects streams via `isinstance(filename, str)` → adds FFmpeg reconnect options, skips
`codec=copy`. Wachsende Dateien (`is_growing` via `dl.is_incomplete`): Wiedergabe- und Resume-Regeln → [ADR
0001](../adr/0001-progressiver-download-statt-cdn-stream.md).
`prefetch_next()` (Worker `_prefetch_one`) skips download for videos > 20 min.

## Persistenz & Dauerbetrieb (schwache Hardware)

Grundsatz „kein blockierendes File-I/O im Event-Loop", Debounce-Loop, Flush-Garantien und reduzierter
Metadaten-Cache → [ADR 0005](../adr/0005-persistenz-debouncing.md). Windows-sichere Löschungen (`safe_unlink`,
Pending-Delete-Liste, `.inprogress`-Sidecar) und die `!restart`-Mechanik → [ADR
0003](../adr/0003-windows-native-zielplattform.md).

- **`DOWNLOADS_MAX_MB`** (`.env`, Default 0 = aus = heutiges Verhalten): nach jedem Download löscht
  `dl.cleanup_downloads()` (to_thread) die ältesten Dateien (mtime) aus `data/downloads/`, bis das Limit passt.
  Tabu: Songs in Queue/`current_track` (`protected_provider` aus `music.py`; Schutz über
  Cache→`prepare_filename` **und** Titel-Stem), `dl.last_resolved_file` (aktive FFmpeg-Quelle, aus dem letzten
  `resolve_track`-Ergebnis) und der frisch geladene Autoplay-Song (`extra_protected`). Fehler werden
  geschluckt — Cleanup löscht im Zweifel lieber nichts.
- **HTTP:** `lyrics_cmd` nutzt die geteilte `self._http_session` (cog_load→cog_unload; `_http()` erstellt bei
  geschlossener Session eine neue).

## Audio Configuration

Default format: `webm`. Default EQ preset: `punchy`. Filter chains in `cogs/presets.py` (`EQ_PRESETS`).
Presets: `bassboost`, `flat`, `vocalboost`, `superbass`, `punchy`, `nightcore`, `karaoke`, `8d`.
`!eq` mid-song: restarts current track with new filter (prepends to queue, calls stop).
`!format mp3|webm` → `update_ydl()` → `self.dl.rebuild()` recreates all five instances (`!eq` baut nichts neu).
FFmpeg filter notes and "do not add" list → comments at top of `cogs/presets.py`.
