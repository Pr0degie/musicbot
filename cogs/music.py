# Hier lebt die gesamte Musik-Logik: Queue, Downloads, Wiedergabe, EQ und Autoplay.
# Kurz gesagt: die wichtigste Datei im ganzen Bot. Treat her well.

import asyncio
import json
import random
import re
import time
import urllib.parse
from collections import deque

import aiohttp

import psutil

import config
from utils.files import atomic_write_text
from utils.logger import logger
from utils.tasks import spawn
from utils.voice import connect_voice, stop_playback
from utils.i18n import t
from utils.link_play import without_mix
from utils.paths import DATA_DIR
from utils.url_check import enforce_url_policy
from utils.checks import check_same_voice, require_same_voice, require_admin
from utils.ffmpeg import ffmpeg_header_opts, stderr_tail, classify_ffmpeg_error
from utils.text import clean_title, parse_time, progress_bar
from discord.ext import commands, tasks
from cogs.downloader import Downloader
from cogs.downloader_ydl import PLAYLIST_LIMIT
from utils.autoplay import choose_autoplay_candidate, entry_url, select_autoplay_candidates, yt_video_id
from cogs.presets import EQ_PRESETS
from cogs.music_radio import RadioMixin
from cogs.music_stats import StatsMixin
from cogs.music_queue_io import QueuePersistenceMixin
from cogs.music_favorites import FavoritesMixin, load_favorites
from cogs.music_playlists import PlaylistMixin
from cogs.music_voice_ui import VoiceLifecycleMixin, PlaybackUiMixin
from cogs.music_voice_guard import VoiceGuardMixin
from cogs.music_playback import PlaybackMixin
from cogs.music_enqueue import _YTDLP_FAILED, search_query, start_early

SCORE_FILE = DATA_DIR / "play_counts.json"


def load_play_counts(path=None) -> dict:
    """Liest play_counts.json: {url: {"title": str, "count": int}}.

    Fehlt die Datei → {}. Eine kaputte Datei (kein JSON, kein Objekt, einzelne
    unbrauchbare Einträge – typisch nach einer Handänderung) darf den Bot nicht
    lahmlegen: _record_play läuft bei jedem Songstart, ein falsch geformter
    Zähler ließe dort jeden Track scheitern. Brauchbare Einträge bleiben, der
    Rest wird ignoriert (wie bei radio_stations.json und favorites.json)."""
    path = SCORE_FILE if path is None else path
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as e:   # JSONDecodeError, UnicodeDecodeError
        logger.warning(f"[Score] {path} ist unlesbar ({type(e).__name__}) – starte mit leeren Zählern.")
        return {}
    if not isinstance(data, dict):
        logger.warning(f"[Score] {path} hat ein unerwartetes Format – starte mit leeren Zählern.")
        return {}
    counts = {
        url: entry for url, entry in data.items()
        if isinstance(entry, dict) and isinstance(entry.get("title"), str)
        and isinstance(entry.get("count"), int) and not isinstance(entry.get("count"), bool)
    }
    if len(counts) != len(data):
        logger.warning(f"[Score] {len(data) - len(counts)} unbrauchbare Einträge in {path} ignoriert.")
    return counts


class MusicCommands(RadioMixin, StatsMixin, QueuePersistenceMixin, FavoritesMixin, PlaylistMixin,
                    VoiceLifecycleMixin, VoiceGuardMixin, PlaybackUiMixin, PlaybackMixin,
                    commands.Cog):
    """Cog für alle Musikbefehle: Wiedergabe, Queue, EQ, Autoplay.

    Radio-, Statistik-, Queue-Persistenz-, Favoriten- und Playlist-Befehle sind in Mixins ausgelagert
    (cogs/music_radio.py, music_stats.py, music_queue_io.py, music_favorites.py, music_playlists.py) – sie teilen sich
    denselben Instanz-State und werden über die MRO als Cog-Commands registriert.
    """

    # Maximale Anzahl an Titeln die aus einer Playlist eingelesen werden.
    HARD_PLAYLIST_LIMIT = PLAYLIST_LIMIT
    # Sekunden ohne User im Channel bevor der Bot den Channel verlässt.
    AUTO_LEAVE_SECONDS = 300
    # Sekunden ohne Wiedergabe (Queue leer, kein Autoplay) bevor der Bot den
    # Channel verlässt. 2 Stunden – der Bot bleibt lange verfügbar und räumt
    # sich erst danach selbst auf.
    IDLE_LEAVE_SECONDS = 7200
    # Klassen-Defaults, damit auch ohne __init__ erzeugte Instanzen (Tests via
    # __new__) einen definierten Zustand haben. _score_dirty: gesetzt von
    # _record_play, geleert von _persist_flush_loop/_flush_scores_now.
    _score_dirty = False
    # Eine wiederverwendete aiohttp-Session für alle HTTP-Aufrufe des Cogs
    # (lyrics.ovh) – erstellt in cog_load, geschlossen in cog_unload.
    _http_session = None

    # Diese zustandslosen Helfer leben jetzt in utils/ (ffmpeg.py, text.py).
    # Die Klassen-Aliase bleiben, weil Tests und interne Aufrufer sie über die
    # Klasse ansprechen (MusicCommands._stderr_tail, self._parse_time, …) bzw.
    # dort patchen – die Aliase halten diese Zugriffs-/Patch-Punkte stabil.
    _ffmpeg_header_opts = staticmethod(ffmpeg_header_opts)
    _stderr_tail = staticmethod(stderr_tail)
    _classify_ffmpeg_error = staticmethod(classify_ffmpeg_error)
    _parse_time = staticmethod(parse_time)
    _progress_bar = staticmethod(progress_bar)

    # Verlauf der gespielten Songs (ältester links) für den ⏮-Button, der
    # damit mehrere Schritte zurückgehen kann. Lazy angelegt, weil Tests den
    # Cog ohne __init__ bauen.
    _PLAY_HISTORY_MAX = 25
    _play_history = None

    def _history(self) -> deque:
        if self._play_history is None:
            self._play_history = deque(maxlen=self._PLAY_HISTORY_MAX)
        return self._play_history

    @property
    def last_played(self):
        """Der Song vor dem laufenden (url, title, duration) – oberster Eintrag
        des Verlaufs, None ohne Verlauf. Für !replay, Autoplay und ⏮."""
        history = self._history()
        return history[-1] if history else None

    @last_played.setter
    def last_played(self, track):
        """Ein Track legt sich oben auf den Verlauf (nicht doppelt, wenn er schon
        oben liegt). None nimmt den obersten Eintrag weg: ⏮ hat ihn verbraucht
        oder er startet gerade selbst – darunter kommt der Song davor zum Vorschein."""
        history = self._history()
        if track is None:
            if history:
                history.pop()
        elif not history or history[-1][0] != track[0]:
            history.append(track)

    def __init__(self, bot):
        self.bot = bot

        # deque statt list, weil popleft() in O(1) läuft – bei langen Queues
        # ist das deutlich schneller als list.pop(0).
        self.queue = deque()

        self.is_playing = False
        self.current_track = None   # Aktuell spielender Song (url, title, duration) – für !now
        self._play_history = deque(maxlen=self._PLAY_HISTORY_MAX)   # last_played, ⏮, !replay
        self.prefetch_task = None         # Läuft im Hintergrund während ein Song spielt
        self._autoplay_prefetch_task = None  # Sucht+lädt nächsten Autoplay-Song vor
        self._autoplay_queued_url = None     # URL die zuletzt von Autoplay in die Queue gelegt wurde
        self._recently_played: deque = deque(maxlen=15)       # URLs der zuletzt gespielten Songs
        self._recently_played_titles: deque = deque(maxlen=15)  # normalisierte Titel (Subset-Duplikat-Check)
        self.auto_leave_task = None # Timer: verlässt Channel wenn alle User weg sind
        self.idle_leave_task = None # Timer: verlässt Channel nach langer Stille (gegen 1006)
        self._last_ctx = None       # Letzter Wiedergabe-Kontext – für Reconnect-Watchdog
        self._stuck_ticks = 0       # Aufeinanderfolgende Watchdog-Ticks im Hänge-Zustand
        self._stopped_by_user = False  # True nach !stop/!x – unterdrückt den Watchdog-Restart
        self.text_channel = None    # Letzter Textkanal – für Auto-Leave-Nachricht
        self._move_backs = deque()     # Zeitpunkte des Zurückgehens (Move-Schutz)
        self._move_lock = asyncio.Lock()
        self._audit_seen = {}          # Audit-Log-Eintrag-ID → count (Move-Schutz)
        self._audit_warned = False     # fehlendes Audit-Log-Recht nur einmal loggen
        self.now_playing_msg = None # Aktuelle "Jetzt läuft"-Nachricht – für Button-Cleanup
        self.now_playing_view = None  # MusicControlView der Karte – für Live-Edit des Fortschrittsbalkens
        self._np_title = None       # Titel/Sender der aktuellen Karte – für ihren Rückbau zur Textzeile
        self.track_start_time = None  # Zeitstempel kurz vor play() – FFmpeg-Crash-Erkennung
        self._np_paused_total = 0.0   # aufsummierte Pausensekunden des aktuellen Songs
        self._np_paused_at = None     # monotonic-Zeitstempel seit Pause-Beginn (None = läuft)
        self._np_last_desc = None     # zuletzt gesetzte Balken-Zeile – spart redundante Edits
        self._skip_resolving = False  # Gesetzt von SearchAutoplayView: Alternative gewählt, während ihr Treffer auflöst
        # Generationszähler gegen Race-Zuweisungen: Stirbt ein Track schneller als die
        # awaits im Post-Play-Teil von play_next, läuft der Leere-Queue-Cleanup zuerst –
        # späte Zuweisungen des toten Durchlaufs würden ihn sonst überschreiben (der
        # _progress_loop editiert dann endlos eine tote Nachricht → Discord-429).
        self._track_generation = 0
        # (msg, title) der letzten Now-Playing-Nachricht nach Queue-Ende: Referenzen für
        # den _progress_loop werden im Cleanup gekappt, aber die Buttons der Nachricht
        # sollen erst beim nächsten Track entfernt werden (Resume/Autoplay bleiben nutzbar).
        self._ended_np = None
        # Karte des zuletzt übersprungenen Songs (!s, ⏭): beim Wechsel löscht
        # _retire_np_message sie, statt sie zur Textzeile zurückzubauen.
        self._skipped_np_msg = None
        # URL, für die gerade ein Stream-Retry läuft (Sofort-Tod + Input-Fehler →
        # genau EIN Neuversuch mit frischer URL). Verhindert Retry-Schleifen und
        # doppelte Play-Counts; wird bei normalem Track-Ende wieder gelöscht.
        self._stream_retry_url = None
        # URL, die nach zwei toten Stream-Versuchen als letzter Anlauf lokal
        # heruntergeladen wird (yt_dlp-eigener HTTP-Client statt FFmpeg – von
        # CDN-403s gegen FFmpeg meist nicht betroffen). Lebenszyklus wie
        # _stream_retry_url; beide zusammen begrenzen einen Track auf 3 Versuche.
        self._force_download_url = None
        # Progressiver Download: Endet die wachsende Datei vorzeitig (FFmpeg hat
        # den Download überholt), wird der Track mit -ss wieder vorn eingereiht.
        # Mechanik wie _stream_retry_url (kein doppelter Play-Count); die Kappe
        # verhindert Endlos-Resumes bei stotterndem Download.
        self._progressive_resume_url = None
        self._progressive_resume_count = 0
        # One-Shot-Flag: absichtlicher Stopp (Skip, !now, !eq, !seek, Auto-Leave …)
        # → after_playing darf die wachsende Datei NICHT wieder einreihen.
        # Gesetzt via _stop_for_advance(), konsumiert (und gelöscht) in after_playing.
        self._suppress_resume = False

        # Standard-EQ und -Format beim Start
        self.equalizer = "punchy"
        self.audio_format = "webm"

        # Loop-Modi: None = aus, "song" = aktuellen Song wiederholen, "queue" = ganze Queue loopen
        self.loop_mode = None

        # Zählt gespielte Songs – alle 50 Songs werden yt_dlp-Instanzen neu erstellt,
        # damit deren interne Caches (Signatur-Parser, Format-Metadaten) nicht unbegrenzt wachsen.
        self._songs_played = 0

        self.eq_presets = EQ_PRESETS

        # Autoplay ist standardmäßig aus – niemand will, dass der Bot
        # nach Mitternacht eigenständig Jazz spielt.
        self.autoplay_enabled = False

        # Radio-Modus
        self.is_radio = False
        self.radio_station_name = None
        self.radio_stream_url = None
        self._radio_reconnect_count = 0

        # Event wird gesetzt wenn FFmpeg stoppt – ersetzt Sleep-Loop-Polling.
        self._playback_done = asyncio.Event()
        self._playback_done.set()

        # Seek-Offset in Sekunden für den nächsten play_next()-Aufruf.
        self._seek_offset: int = 0
        # Track, für den der Offset gilt – ein anderer Track erbt ihn nie.
        self._seek_offset_url = None
        # Track, der nur neu angesetzt wird (!seek, !eq, Voice-Reparatur) –
        # zählt nicht erneut für !score (music_playback._take_restart).
        self._restart_url = None
        # Startposition des laufenden Tracks (der konsumierte _seek_offset) –
        # die Voice-Reparatur braucht sie, um an der Hörposition fortzusetzen.
        self._current_seek_offset: int = 0

        # Voice-Reparatur nach Gateway-Abbruch (music_voice_ui.py).
        self._gw_last_recv = time.monotonic()  # letztes Paket vom Gateway
        self._gw_zombie = False                # Gateway war vor dem Reconnect tot still
        self._gw_ready_seen = False            # erstes on_ready ist kein Reconnect
        self._heal_candidates = {}             # guild_id → Voice-Client vor dem Abbruch
        self._heal_task = None
        self._voice_healing = False            # True während des Neuaufbaus → play_next pausiert

        self._start_time = time.monotonic()
        self._process = psutil.Process()

        self._play_counts: dict = load_play_counts()
        self._favorites = load_favorites()   # gemeinsame Liste des Servers (⭐, !fav)

        # Downloader hält alle yt_dlp-Instanzen und den Metadaten-Cache.
        self.dl = Downloader(self.audio_format)
        # Downloads-Cleanup (DOWNLOADS_MAX_MB): welche Songs dürfen NIE
        # gelöscht werden – Queue + current_track, geliefert bei jedem Lauf.
        self.dl.protected_provider = self._protected_tracks
        logger.info("[INIT] MusicCommands erfolgreich initialisiert.")

    def _protected_tracks(self):
        """(urls, titles) aller Songs, deren Downloads der Cleanup nicht anfassen darf."""
        urls = [url for url, _ in self.queue]
        titles = [title for _, title in self.queue]
        if self.current_track:
            url, title, *_ = self.current_track
            urls.append(url)
            titles.append(title)
        return urls, titles

    async def cog_load(self):
        spawn(self.dl.warmup(), "yt_dlp-Warmup")
        self._voice_watchdog.start()
        self._progress_loop.start()
        self._persist_flush_loop.start()
        self._http_session = aiohttp.ClientSession()

    async def cog_unload(self):
        self._voice_watchdog.cancel()
        self._progress_loop.cancel()
        self._persist_flush_loop.cancel()
        if self.idle_leave_task and not self.idle_leave_task.done():
            self.idle_leave_task.cancel()
        self._cancel_dm_timer()
        # Gedebouncte Writes dürfen beim Entladen nicht verloren gehen.
        self._flush_scores_now()
        self.dl.flush_cache_now()
        if self._http_session is not None and not self._http_session.closed:
            await self._http_session.close()

    def _http(self) -> aiohttp.ClientSession:
        """Die geteilte HTTP-Session des Cogs. Ist sie unerwartet geschlossen
        (oder cog_load lief nie, z. B. in Tests), wird eine neue erstellt statt
        einen Fehler zu werfen."""
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession()
        return self._http_session

    def update_ydl(self):
        """Baut yt_dlp-Instanzen neu auf. Cache-Einträge für Queue-Songs bleiben erhalten."""
        keep = {url for url, _ in self.queue}
        if self.current_track:
            keep.add(self.current_track[0])
        self.dl.rebuild(self.audio_format, keep_urls=keep)

    def _record_play(self, url: str, title: str):
        entry = self._play_counts.get(url)
        if entry:
            entry["count"] += 1
            entry["title"] = title
        else:
            self._play_counts[url] = {"title": title, "count": 1}
        # Kein sofortiger Disk-Write: _persist_flush_loop schreibt spätestens
        # alle 30 s im Worker-Thread. Bewusster Trade-off für den Dauerbetrieb
        # auf schwacher Hardware: bei einem harten Crash können bis zu 30 s
        # Play-Counts verloren gehen – akzeptiert. cog_unload und !restart
        # flushen zusätzlich sofort (_flush_scores_now).
        self._score_dirty = True

    def _flush_scores_now(self):
        """Synchroner Score-Flush für Shutdown-Pfade (cog_unload, !restart)."""
        if not self._score_dirty:
            return
        self._score_dirty = False
        try:
            atomic_write_text(
                SCORE_FILE,
                json.dumps(self._play_counts, ensure_ascii=False, indent=2),
            )
        except Exception as e:
            self._score_dirty = True
            logger.warning(f"[Score] Fehler beim Speichern: {e}")

    @tasks.loop(seconds=30)
    async def _persist_flush_loop(self):
        """Schreibt geänderte Play-Counts und den Metadaten-Cache gebündelt
        (Debounce) im Worker-Thread."""
        if self._score_dirty:
            self._score_dirty = False
            # Snapshot per json.dumps auf dem Event-Loop, damit der Worker-Thread
            # nie ein Dict serialisiert, das gleichzeitig mutiert wird.
            payload = json.dumps(self._play_counts, ensure_ascii=False, indent=2)
            try:
                await asyncio.to_thread(atomic_write_text, SCORE_FILE, payload)
            except Exception as e:
                self._score_dirty = True
                logger.warning(f"[Score] Fehler beim Speichern: {e}")
        await self.dl.flush_cache()

    @commands.command(name="reloadcookies")
    @require_admin()
    async def reloadcookies(self, ctx):
        """Lädt die cookies.txt neu ohne Bot-Neustart (nach manuellem Upload auf den Server)."""
        # Expliziter Wunsch → Cookie-Modus an, auch wenn cookielos gerade läuft (ADR 0010).
        self.dl.enable_cookie_mode("!reloadcookies")
        self.update_ydl()
        from config import YDL_COOKIES_FILE, YDL_BROWSER
        if YDL_COOKIES_FILE:
            source = f"`{YDL_COOKIES_FILE}`"
        elif YDL_BROWSER:
            source = f"Browser ({YDL_BROWSER})"
        else:
            source = "keine Cookie-Quelle konfiguriert"
        await ctx.send(t("misc.cookies_reloaded", source=source))

    @commands.command(usage="!format <mp3|webm>")
    @require_admin()
    async def format(self, ctx, typ: str):
        """Wechselt das Audioformat (mp3 oder webm). Wirkt ab dem nächsten Track."""
        if typ.lower() in ["mp3", "webm"]:
            self.audio_format = typ.lower()
            self.update_ydl()
            # Kleiner Hinweis, falls gerade etwas läuft – der aktuelle Track
            # wird nicht neu gestartet, das wäre nervig.
            note = t("status.format_note") if self.is_playing else ""
            await ctx.send(t("status.format_set", format=self.audio_format, note=note))
        else:
            await ctx.send(t("error.invalid_format"))

    async def autoplay(self, ctx):
        """Sucht einen zum letzten Song passenden Track und reiht ihn ein.

        Nutzt den Titel des zuletzt gespielten Songs als Suchbasis, damit das
        Ergebnis thematisch passt. Autoplay bleibt an, bis es per Button wieder
        ausgeschaltet wird – es ist kein One-Shot.
        """
        # Referenz-Track: aktueller Song wenn vorhanden, sonst letzter gespielter
        ref_url = None
        ref_title = None
        if self.current_track:
            ref_url, ref_title, *_ = self.current_track
        elif self.last_played:
            ref_url, ref_title, *_ = self.last_played

        # YouTube Mix/Radio-URL: gibt echte Empfehlungen basierend auf dem Video
        yt_id = yt_video_id(ref_url)

        if yt_id:
            # YouTube-eigene Empfehlungen via RD-Mix-Playlist
            fetch_url = f"https://www.youtube.com/watch?v={yt_id}&list=RD{yt_id}"
            logger.info(f"[Autoplay] Lade YouTube-Mix für Video {yt_id} (Basis: {ref_title!r})")
        else:
            # Fallback für Nicht-YouTube-Quellen: titelbasierte Suche
            fetch_url = f"ytsearch5:{ref_title}" if ref_title else "ytsearch5:top music"
            logger.info(f"[Autoplay] Kein YT-Video-ID – Suche per Query: {fetch_url!r}")

        try:
            info = await self.dl.extract_info_async(fetch_url, "autoplay")
            entries = (info.get("entries") or []) if info else []

            candidates = select_autoplay_candidates(
                entries, ref_url, self._recently_played, self._recently_played_titles,
                ref_title=ref_title,
            )

            if not candidates:
                await ctx.send(t("error.autoplay_no_results"))
                logger.warning("[Autoplay] Keine nutzbaren Einträge im Mix")
                return

            chosen = choose_autoplay_candidate(candidates)
            url = entry_url(chosen)
            title = clean_title(chosen.get("title", t("misc.unknown")))

            self.queue.appendleft((url, title))
            self._autoplay_queued_url = url
            logger.info(f"[Autoplay] Hinzugefügt: {title} ({url})")
            await ctx.send(t("status.autoplay_added", title=title), delete_after=20)
            if not self.is_playing:
                self.is_playing = True
                await self.play_next(ctx)
        except asyncio.TimeoutError:
            await ctx.send(t("error.autoplay_timeout"))
            logger.warning("[Autoplay] Timeout bei extract_info")
        except Exception:
            await ctx.send(t("error.autoplay_error"))
            logger.exception("[Autoplay Fehler]")

    async def _ensure_voice(self, ctx) -> bool:
        """Stellt sicher, dass der Bot im Voice-Channel des Users ist.

        Verbindet automatisch wenn nötig. Gibt True zurück wenn verbunden,
        False wenn der User selbst in keinem Channel ist (mit Fehlermeldung).
        """
        if ctx.voice_client is not None:
            return True
        if not ctx.author.voice:
            await ctx.send(t("error.no_voice"))
            return False
        try:
            await connect_voice(ctx.author.voice.channel)
            logger.info(f"[Auto-Join] Verbunden mit: {ctx.author.voice.channel.name}")
        except Exception as e:
            await ctx.send(t("error.connect_failed", err=f"{type(e).__name__}: {str(e)[:100]}"))
            return False
        return True

    async def _hint_no_voice(self, ctx) -> bool:
        """Für Befehle, die einreihen und starten, aber nicht selbst beitreten
        (!loadq, !favs play, !replay): True, wenn der Bot in keinem Voice-Channel
        ist – dann steht der Hinweis im Chat und der Start entfällt."""
        if ctx.voice_client is not None:
            return False
        await ctx.send(t("status.queued_no_voice"))
        return True

    @commands.command()
    async def p(self, ctx, *, eingabe: str = None):
        """Spielt eine URL, Playlist oder Suchbegriff. Bei Suche werden 3 Treffer zur Auswahl angezeigt."""
        if not eingabe:
            await ctx.send(t("error.p_usage"))
            return
        logger.info(f"[p] Eingabe erhalten: {eingabe}")
        eingabe = without_mix(eingabe)

        # Einreihen darf jeder – aber bei laufendem Radio beendet !p den Sender
        # (Radio-Übernahme). Das ist ein Wiedergabe-Stopp → REQUIRE_SAME_VOICE.
        if self.is_radio and not await check_same_voice(ctx):
            return

        # yt_dlp-Abfrage sofort starten – parallel zum Voice-Join (beim ersten
        # !p ein voller Handshake) statt dahinter. Scheitert der Join, läuft sie
        # ins Leere (start_early schluckt das Ergebnis).
        is_search = not eingabe.startswith("http")
        # Vor der Abfrage: yt_dlp ruft jede http(s)-Adresse von diesem Rechner aus ab.
        if not is_search and not await enforce_url_policy(ctx, eingabe):
            return
        # Einfache Heuristik: Wenn "playlist?" oder "list=" in der URL steht,
        # ist es eine Playlist. Funktioniert für alle gängigen YouTube-Playlist-URLs.
        is_playlist = "playlist?" in eingabe or "list=" in eingabe
        if is_search:
            pending = start_early(self.dl.extract_info_async(search_query(eingabe), "search"))
        else:
            pending = start_early(self.dl.extract_info_async(eingabe, "playlist" if is_playlist else "url"))

        if not await self._ensure_voice(ctx):
            return

        await self._stop_radio_for_takeover(ctx)

        # Wenn kein http am Anfang → Suchbegriff → ersten Treffer sofort abspielen,
        # Treffer 2 und 3 als Buttons anzeigen falls es der Falsche war.
        # Insert-Semantik ("evict_or_back"): siehe _search_and_enqueue-Docstring.
        if is_search:
            queued = await self._search_and_enqueue(
                ctx, eingabe, log_tag="p", timeout_key="error.search_timeout",
                insert="evict_or_back", with_alts_key="status.playing_with_alts",
                no_alts_key="status.added", pending=pending,
            )
            if not queued:
                return
            await self._start_or_prefetch(ctx)
            return

        # --- Ab hier: direkte URL oder Playlist ---

        info = await self._extract_info_or_report(
            ctx, eingabe, "playlist" if is_playlist else "url",
            status_key="status.processing", timeout_key="error.processing_timeout",
            error_key="error.url_error",
            log_msg="[p] Fehler beim Abrufen von yt_dlp-Infos",
            pending=pending,
        )
        if info is _YTDLP_FAILED:
            return

        if "entries" in info:
            entries = info["entries"]
            # entries ist auf PLAYLIST_LIMIT + 1 gekappt, playlist_count nennt die echte Länge.
            await ctx.send(t("status.playlist_detected", title=info.get("title", t("misc.unnamed_playlist")),
                             count=info.get("playlist_count") or len(entries)))
            added_count = 0
            for entry in entries:
                if added_count >= self.HARD_PLAYLIST_LIMIT:
                    await ctx.send(t("error.playlist_limit", limit=self.HARD_PLAYLIST_LIMIT))
                    break
                # webpage_url ist immer die echte YouTube-URL.
                # url kann bei Suchergebnissen eine direkte Stream-URL sein → zuletzt prüfen.
                url = entry.get("webpage_url") or entry.get("url")
                title = clean_title(entry.get("title", t("misc.unknown_title")))
                if url:
                    self.queue.append((url, title))
                    added_count += 1
            await ctx.send(t("status.playlist_added", count=added_count))
        else:
            # Ohne webpage_url (z. B. direkte Datei-/Stream-URL) zählt die Eingabe –
            # wie in _fetch_single_track_info für !next/!now.
            url = info.get("webpage_url") or eingabe
            title = clean_title(info.get("title", t("misc.unknown_title")))
            # Warnen wenn der Titel schon in der Queue ist – könnte ein Versehen sein
            dup_pos = next((i + 1 for i, (_, qt) in enumerate(self.queue) if qt == title), None)
            if dup_pos:
                await ctx.send(t("status.duplicate_warning", title=title, pos=dup_pos))
            evicted = self._evict_autoplay_song() if self.autoplay_enabled else None
            if evicted:
                logger.info(f"[p] Autoplay-Song verdrängt: {evicted}")
                self.queue.appendleft((url, title))
            else:
                self.queue.append((url, title))
            if not self.is_playing:
                # Startet gleich → Download schon während des ctx.send anstoßen.
                self.dl.prime_first_hit(url, title)
            await ctx.send(t("status.added", title=title))

        await self._start_or_prefetch(ctx)

    @commands.command(name="stop")
    @require_same_voice()
    async def stop(self, ctx):
        """Beendet Radio-Modus oder aktuelle Wiedergabe (Queue bleibt erhalten)."""
        if self.is_radio:
            self._stop_radio()
            if ctx.voice_client and ctx.voice_client.is_playing():
                stop_playback(ctx.voice_client)
            await ctx.send(t("status.radio_stopped"))
        elif ctx.voice_client and (ctx.voice_client.is_playing() or ctx.voice_client.is_paused()):
            self.is_playing = False
            self._stopped_by_user = True   # Watchdog soll hier nicht von selbst neu starten
            self._stop_for_advance(ctx.voice_client)
            await ctx.send(t("status.playback_stopped"))
        elif self._cancel_dm_resume():   # Ruhezeit nach der DM-Sprachausgabe (ADR 0016)
            await ctx.send(t("status.playback_stopped"))
        else:
            await ctx.send(t("error.nothing_playing"))

    @commands.command(name="next")
    async def next_song(self, ctx, *, eingabe):
        """Fügt einen Song an die erste Stelle der Queue ein (spielt als nächstes).
        Format: !next URL  oder  !next URL||Titel  oder  !next Suchbegriff"""
        # Wie bei !p: die Radio-Übernahme beendet den Sender → REQUIRE_SAME_VOICE.
        if self.is_radio and not await check_same_voice(ctx):
            return
        # URL||Titel prüft seinen URL-Teil unten selbst.
        if eingabe.startswith("http") and "||" not in eingabe and not await enforce_url_policy(ctx, eingabe):
            return
        if not await self._ensure_voice(ctx):
            return

        await self._stop_radio_for_takeover(ctx)

        # Format: URL||Titel → direkt ohne yt_dlp-Lookup hinzufügen
        if "||" in eingabe:
            parts = eingabe.split("||", 1)
            url = parts[0].strip()
            title = parts[1].strip()
            if not await enforce_url_policy(ctx, url):
                return
            self.queue.appendleft((url, title))
            await ctx.send(t("status.next_added", title=title))
            await self._start_or_prefetch(ctx)
            return

        # Suchbegriff → ersten Treffer an erste Stelle, Alternativen als Buttons
        if not eingabe.startswith("http"):
            queued = await self._search_and_enqueue(
                ctx, eingabe, log_tag="next", timeout_key="error.search_timeout_short",
                insert="front", with_alts_key="status.next_with_alts",
                no_alts_key="status.next_added", base_content_key="status.next_added",
            )
            if not queued:
                return
            await self._start_or_prefetch(ctx)
            return

        # Direkte URL → yt_dlp-Lookup
        result = await self._fetch_single_track_info(ctx, eingabe, "next")
        if result is None:
            return
        url, title = result
        self.queue.appendleft((url, title))
        await ctx.send(t("status.next_added", title=title))
        await self._start_or_prefetch(ctx)

    @commands.command(name="s")
    @require_same_voice()
    async def skip(self, ctx):
        """Überspringt den aktuellen Track. Bei Radio: beendet den Radio-Modus."""
        if self.is_radio:
            self._stop_radio()
            if ctx.voice_client and ctx.voice_client.is_playing():
                stop_playback(ctx.voice_client)
            await ctx.send(t("status.radio_stopped"), delete_after=20)
            if self.queue:
                self.is_playing = True
                await self.play_next(ctx)
            return
        if ctx.voice_client and ctx.voice_client.is_playing():
            self._skipped_np_msg = self.now_playing_msg   # Karte verschwindet beim Wechsel
            self._stop_for_advance(ctx.voice_client)   # stumm: die neue Karte ist Rückmeldung genug
        else:
            await ctx.send(t("error.no_song_playing"))

    @commands.command(name="x")
    @require_same_voice()
    async def pause(self, ctx):
        """Pausiert die Wiedergabe und aktualisiert is_playing."""
        if ctx.voice_client and ctx.voice_client.is_playing():
            ctx.voice_client.pause()
            self._mark_paused()   # Fortschrittsbalken einfrieren
            # is_playing muss hier auf False, damit !resume und !p
            # erkennen, dass gerade nichts aktiv abgespielt wird.
            self.is_playing = False
            self._stopped_by_user = True   # Pause ist gewollt – Watchdog nicht eingreifen
        elif self._cancel_dm_resume():   # Ruhezeit nach der DM-Sprachausgabe (ADR 0016)
            await ctx.send(t("status.playback_stopped"))
        else:
            await ctx.send(t("error.no_song_playing"))

    @commands.command()
    @require_same_voice()
    async def resume(self, ctx):
        """Setzt die Wiedergabe fort. Startet auch, wenn is_playing False aber Queue voll ist."""
        if ctx.voice_client and ctx.voice_client.is_paused():
            ctx.voice_client.resume()
            self._mark_resumed()   # Pausendauer einrechnen, Balken läuft ohne Sprung weiter
            self.is_playing = True
            # Pause hatte _stopped_by_user gesetzt – ohne Reset blieben Autoplay,
            # Progressive-Resume und Watchdog bis zum Songende unterdrückt.
            self._stopped_by_user = False
        elif not self.is_playing and self.queue:
            # Edge-Case: Bot im Kanal, Queue nicht leer, aber nichts läuft.
            # Kann passieren wenn der Bot disconnected und reconnectet wurde.
            logger.info("[Auto-Start] Queue nicht leer, starte nächsten Song.")
            self._claim_start()
            await self.play_next(ctx)
        else:
            await ctx.send(t("error.no_song_to_resume"))

    @commands.command(name="now")
    @require_same_voice()
    async def now_playing(self, ctx, *, eingabe: str = None):
        """Spielt einen Song sofort ab (stoppt den aktuellen). !now <Suche, URL oder Queue-Position>"""
        if not eingabe:
            await ctx.send(t("error.now_usage"))
            return

        # Zahl → Song an dieser Queue-Position sofort abspielen
        try:
            n = int(eingabe)
            if not self.queue:
                await ctx.send(t("error.queue_empty"))
                return
            if not (1 <= n <= len(self.queue)):
                await ctx.send(t("error.invalid_index_range", count=len(self.queue)))
                return
            if not await self._ensure_voice(ctx):
                return
            # Läuft Radio, übernimmt der Song wie bei !p/!next – sonst hielte
            # after_radio den Stopp unten für einen Stream-Abbruch und verbände
            # den Sender neu, statt den Song zu starten.
            was_radio = self.is_radio
            await self._stop_radio_for_takeover(ctx)
            if not (1 <= n <= len(self.queue)):
                # Die Queue hat sich während der awaits oben geändert.
                await ctx.send(t("error.invalid_index_range", count=len(self.queue)))
                return
            queue_list = list(self.queue)
            entry = queue_list.pop(n - 1)
            queue_list.insert(0, entry)
            self.queue = deque(queue_list)
            self._evict_autoplay_song()
            await ctx.send(t("status.playing", title=entry[1]))
            await self._advance_to_front(ctx, was_radio)
            return
        except ValueError:
            pass  # Kein Integer → weiter mit Suche/URL

        if eingabe.startswith("http") and not await enforce_url_policy(ctx, eingabe):
            return
        if not await self._ensure_voice(ctx):
            return

        was_radio = self.is_radio
        await self._stop_radio_for_takeover(ctx)

        if not eingabe.startswith("http"):
            queued = await self._search_and_enqueue(
                ctx, eingabe, log_tag="now", timeout_key="error.search_timeout",
                insert="evict_front", with_alts_key="status.playing_with_alts",
                no_alts_key="status.playing",
            )
            if not queued:
                return
        else:
            result = await self._fetch_single_track_info(ctx, eingabe, "now")
            if result is None:
                return
            url, title = result
            self._evict_autoplay_song()
            self.queue.appendleft((url, title))
            await ctx.send(t("status.playing", title=title))

        await self._advance_to_front(ctx, was_radio)

    async def _advance_to_front(self, ctx, was_radio: bool):
        """Schluss von !now: den vorn eingereihten Song sofort spielen.

        Läuft ein Song, stoppt ihn _stop_for_advance – sein after_playing
        startet den neuen. Ein pausierter Sender (was_radio) bleibt nach der
        Radio-Übernahme als pausierter Player stehen; sein after_radio startet
        nie einen Song – dann direkt play_next, das ihn selbst verwirft."""
        vc = ctx.voice_client
        if vc and (vc.is_playing() or (vc.is_paused() and not was_radio)):
            self._stop_for_advance(vc)
        elif not self.is_playing:
            self.is_playing = True
            await self.play_next(ctx)

    @commands.command(name="text")
    async def lyrics_cmd(self, ctx):
        """Zeigt den Liedtext des aktuell laufenden Songs via lyrics.ovh an."""
        if not self.current_track:
            await ctx.send(t("error.no_song_playing"))
            return

        title_raw = self.current_track[1]

        # YouTube-Titel folgen meist dem Muster "Artist - Title (Remix/Edit/...)"
        if " - " in title_raw:
            artist, song = title_raw.split(" - ", 1)
            song = re.sub(r'\s*\([^)]*\)', '', song).strip()
            artist = artist.strip()
        else:
            artist = ""
            song = re.sub(r'\s*\([^)]*\)', '', title_raw).strip()

        display = f"**{artist} – {song}**" if artist else f"**{song}**"
        await ctx.send(t("status.searching_lyrics", display=display))

        try:
            # safe="": quote lässt sonst "/" durch – "AC/DC" ergäbe einen zusätzlichen Pfadabschnitt.
            url = (
                f"https://api.lyrics.ovh/v1/{urllib.parse.quote(artist, safe='')}"
                f"/{urllib.parse.quote(song, safe='')}"
            )
            # Geteilte Session (cog_load) statt pro Aufruf eine neue – spart
            # TLS-Handshake und Connection-Aufbau auf schwacher Hardware.
            async with self._http().get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    await ctx.send(t("error.lyrics_not_found"))
                    return
                data = await resp.json(content_type=None)
                lyrics = data.get("lyrics", "").strip()
        except asyncio.TimeoutError:
            await ctx.send(t("error.timeout"))
            return
        except Exception:
            logger.exception("[text] Fehler beim Abrufen des Liedtexts")
            await ctx.send(t("error.lyrics_error"))
            return

        if not lyrics:
            await ctx.send(t("error.lyrics_not_found"))
            return

        # Discord-Limit: 2000 Zeichen pro Nachricht → bei Bedarf aufteilen
        chunks = [lyrics[i:i+1900] for i in range(0, len(lyrics), 1900)]
        for i, chunk in enumerate(chunks):
            header = f"{display}\n" if i == 0 else ""
            await ctx.send(f"{header}```\n{chunk}\n```")

    @commands.command(name="loop")
    @require_same_voice()
    async def loop(self, ctx):
        """Schaltet den Loop-Modus durch: aus → Song wiederholen → Queue loopen → aus."""
        modes = [None, "song", "queue"]
        self.loop_mode = modes[(modes.index(self.loop_mode) + 1) % len(modes)]
        loop_keys = {None: "status.loop_off", "song": "status.loop_song", "queue": "status.loop_queue"}
        await ctx.send(t(loop_keys[self.loop_mode]))

    @commands.command(name="q")
    async def queue_list(self, ctx):
        """Zeigt die aktuelle Queue als reine Textliste mit Blätter-Buttons.

        Seitenumbruch folgt der Zeichenlänge (Discord-Nachrichtenlimit), nicht
        einer festen Songanzahl.
        """
        from views.queue_view import QueueView
        queue_snapshot, autoplay_next_title = self._queue_snapshot()
        view = QueueView(queue_snapshot, self.current_track, self.loop_mode,
                         autoplay_next_title=autoplay_next_title, music_cog=self, ctx=ctx)
        view.message = await ctx.send(content=view.build_content(), view=view)

    @commands.command()
    @require_same_voice()
    async def clear(self, ctx):
        """Leert die Queue, stoppt die Wiedergabe und setzt Loop zurück."""
        snapshot = self._clear_all(ctx.voice_client)
        await self._retire_active_card()
        if snapshot is None:
            await ctx.send(t("status.cleared"))
            return
        from views.music_controls import UndoClearView
        undo = UndoClearView(self, ctx, snapshot)
        undo.message = await ctx.send(t("status.cleared"), view=undo)

    def _clear_all(self, vc):
        """Gemeinsamer Kern von !clear und dem ❌-Button der Now-Playing-Karte.

        Gibt einen Snapshot (laufender Song, Queue, Loop-Modus) für den
        Rückgängig-Button zurück – None, wenn es nichts wiederherzustellen gibt
        (leere Queue und kein Song; Radio lässt sich nicht zurückholen)."""
        track = None if self.is_radio else self.current_track
        snapshot = (track, list(self.queue), self.loop_mode) if (track or self.queue) else None
        self._stop_radio()
        self.queue.clear()
        self.dl.clear_cache()
        self.is_playing = False
        self.current_track = None
        self.loop_mode = None
        self._stopped_by_user = True   # unterdrückt Auto-Advance/Autoplay im after_playing-Callback
        if self.prefetch_task and not self.prefetch_task.done():
            self.prefetch_task.cancel()
        if self._autoplay_prefetch_task and not self._autoplay_prefetch_task.done():
            self._autoplay_prefetch_task.cancel()   # darf die geleerte Queue nicht neu befüllen
        # Auch einen pausierten Song beenden – sonst bliebe er nach dem Leeren
        # pausiert stehen und hielte seine Karte.
        if vc and (vc.is_playing() or vc.is_paused()):
            self._stop_for_advance(vc)
        return snapshot

    def _restore_cleared(self, snapshot) -> int:
        """Rückgängig für !clear/❌: Song und Queue aus dem Snapshot wieder vorn
        einreihen (vor allem, was seitdem dazukam). Startet nichts selbst – das
        macht der Aufrufer, wenn gerade nichts läuft. Gibt die Songanzahl zurück."""
        track, queue, loop_mode = snapshot
        restored = list(queue)
        if track:
            url, title, *_ = track
            restored.insert(0, (url, title))   # lief gerade → wieder als Erstes, von vorn
        self.queue.extendleft(reversed(restored))
        if self.loop_mode is None:
            self.loop_mode = loop_mode
        self._restart_prefetch()   # Queue-Reihenfolge hat sich geändert
        return len(restored)

    def _queue_previous(self, vc):
        """⏮-Button: den vorherigen Song (last_played) als Nächstes einreihen.

        Läuft gerade etwas, rückt der aktuelle Song direkt dahinter (Skip führt
        also wieder zu ihm) und die Wiedergabe wird gestoppt – after_playing
        startet dann den vorherigen. Läuft nichts, reiht die Methode nur ein;
        den Start übernimmt der Aufrufer. Gibt den Titel zurück, None wenn es
        keinen vorherigen Song gibt.

        Der Eintrag wird aus dem Verlauf genommen; ein weiterer Klick geht
        also noch einen Song zurück, statt zwischen zwei Songs zu pendeln."""
        if not self.last_played:
            return None
        lp_url, lp_title, *_ = self.last_played
        active = bool(vc and (vc.is_playing() or vc.is_paused()))
        if active and self.current_track:
            url, title, *_ = self.current_track
            self.current_track = None   # verhindert Doppel-Insert durch den Loop-Zweig in after_playing
            self.queue.appendleft((url, title))
        self.queue.appendleft((lp_url, lp_title))
        self.last_played = None         # verbraucht: der nächste Klick geht einen Song weiter zurück
        self._restart_prefetch()
        if active:
            self._stop_for_advance(vc)
        return lp_title

    def _up_next_title(self):
        """Titel des nächsten Songs für die „Als Nächstes"-Zeile der Karte."""
        return self.queue[0][1] if self.queue else None

    def _queue_snapshot(self):
        """Queue für die !q-Ansicht: (Einträge mit Dauer, Autoplay-Vorschau-Titel).

        Der von _prefetch_autoplay eingereihte Song hängt als letzter Eintrag –
        als „🔮 Als Nächstes"-Zeile zeigen statt als nummerierter Eintrag. Nur
        wenn er wirklich hinten steht, sonst verschöbe das Ausblenden die
        Nummern für !remove/!move."""
        autoplay_next_title = None
        if (self.autoplay_enabled and self._autoplay_queued_url and self.queue
                and self.queue[-1][0] == self._autoplay_queued_url):
            autoplay_next_title = self.queue[-1][1]
        snapshot = [
            (url, title, self.dl._url_cache[url].get("duration") if url in self.dl._url_cache else None)
            for url, title in self.queue
        ]
        if autoplay_next_title is not None:
            snapshot.pop()
        return snapshot, autoplay_next_title

    @commands.command(usage="!remove <position>")
    @require_same_voice()
    async def remove(self, ctx, index: int):
        """Entfernt einen Track an Position n aus der Queue."""
        # deque unterstützt kein pop(index) – kurzer Umweg über eine Liste.
        if 1 <= index <= len(self.queue):
            queue_list = list(self.queue)
            removed = queue_list.pop(index - 1)
            self.queue = deque(queue_list)
            self._restart_prefetch()   # alter Prefetch zielt auf die alte Reihenfolge
            await ctx.send(t("status.removed", title=removed[1]))
        else:
            await ctx.send(t("error.invalid_index"))

    @commands.command()
    @require_same_voice()
    async def move(self, ctx, *, term: str):
        """Verschiebt einen Song an den Anfang der Queue.

        !move 3          → Song an Position 3 nach vorne schieben
        !move songtitel  → ersten Treffer per Titelsuche nach vorne schieben
        """
        if not self.queue:
            await ctx.send(t("error.queue_empty"))
            return

        queue_list = list(self.queue)

        # Zahl → nach Index suchen
        idx = None
        try:
            n = int(term)
            if 1 <= n <= len(queue_list):
                idx = n - 1
            else:
                await ctx.send(t("error.invalid_index_range", count=len(queue_list)))
                return
        except ValueError:
            # Kein Integer → Titelsuche (case-insensitive, Teilstring)
            term_lower = term.lower()
            for i, (_, qt) in enumerate(queue_list):
                if term_lower in qt.lower():
                    idx = i
                    break
            if idx is None:
                await ctx.send(t("error.song_not_found_in_queue", term=term))
                return

        if idx == 0:
            await ctx.send(t("status.already_first", title=queue_list[0][1]))
            return

        entry = queue_list.pop(idx)
        queue_list.insert(0, entry)
        self.queue = deque(queue_list)
        self._restart_prefetch()   # alter Prefetch zielt auf die alte Reihenfolge
        await ctx.send(t("status.moved_to_front", title=entry[1]))

    @commands.command()
    @require_same_voice()
    async def shuffle(self, ctx):
        """Mischt die Queue zufällig durch."""
        # random.shuffle() arbeitet auf Listen, nicht auf deques – also kurz umwandeln.
        if len(self.queue) < 2:
            await ctx.send(t("error.not_enough_to_shuffle"))
        else:
            queue_list = list(self.queue)
            random.shuffle(queue_list)
            self.queue = deque(queue_list)
            self._restart_prefetch()   # alter Prefetch zielt auf die alte Reihenfolge
            await ctx.send(t("status.shuffled"))

    @commands.command()
    @require_same_voice()
    async def replay(self, ctx):
        """Stellt den zuletzt gespielten Song an den Anfang der Queue."""
        if self.last_played:
            lp_url, lp_title, *_ = self.last_played
            self.queue.appendleft((lp_url, lp_title))
            await ctx.send(t("status.replaying", title=lp_title))
            if await self._hint_no_voice(ctx):
                return
            if not self.is_playing:
                self.is_playing = True
                await self.play_next(ctx)
        else:
            await ctx.send(t("error.no_last_song"))

    @commands.command()
    @require_same_voice()
    async def eq(self, ctx, preset: str = None):
        """Setzt einen EQ-Preset oder listet verfügbare Presets auf."""
        if not preset:
            presets = ", ".join(f"**{name}**" if name == self.equalizer else name for name in self.eq_presets)
            await ctx.send(t("status.eq_presets", presets=presets))
            return
        if preset.lower() in self.eq_presets:
            self.equalizer = preset.lower()
            msg = t("status.eq_set", preset=preset)
            # Nicht bei Radio: der Sender läuft ohne EQ-Filter, und sein
            # current_track (Stream-URL, Sendername) gehört nie in die Queue.
            if (not self.is_radio and ctx.voice_client
                    and (ctx.voice_client.is_playing() or ctx.voice_client.is_paused()) and self.current_track):
                tr_url, tr_title, *_ = self.current_track
                self.current_track = None  # verhindert Doppel-Insert durch loop-Branch in after_playing
                self._restart_url = tr_url  # Neustart mit neuem EQ → kein zweiter Play-Count
                self.queue.appendleft((tr_url, tr_title))
                self._stop_for_advance(ctx.voice_client)
                msg += t("status.eq_restart")
            await ctx.send(msg)
        else:
            presets = ", ".join(self.eq_presets.keys())
            await ctx.send(t("error.eq_unknown", presets=presets))

    @commands.command(name="seek")
    @require_same_voice()
    async def seek(self, ctx, zeit: str = None):
        """Springt an eine Position im aktuellen Track. !seek 1:23 oder !seek 83"""
        if not zeit:
            await ctx.send(t("error.seek_usage"))
            return
        offset = self._parse_time(zeit)
        if offset is None or offset < 0:
            await ctx.send(t("error.seek_invalid"))
            return
        if self.is_radio:
            await ctx.send(t("error.seek_radio"))
            return
        if not self.current_track:
            await ctx.send(t("error.no_track"))
            return
        if not ctx.voice_client or not (ctx.voice_client.is_playing() or ctx.voice_client.is_paused()):
            await ctx.send(t("error.no_track"))
            return

        url, title, duration = self.current_track
        if duration and offset >= duration:
            # Hinter dem Songende gäbe es nichts zu spielen (FFmpeg endet sofort).
            # Nur prüfbar, wenn die Dauer bekannt ist.
            await ctx.send(t("error.seek_invalid"))
            return
        mins, secs = divmod(offset, 60)
        self._seek_offset = offset
        self._seek_offset_url = url
        self._restart_url = url    # derselbe Hördurchgang → kein zweiter Play-Count
        self.current_track = None
        self.queue.appendleft((url, title))
        self._stop_for_advance(ctx.voice_client)
        await ctx.send(t("status.seeking", mins=mins, secs=f"{secs:02d}", title=title))

    @commands.command(name="baba")
    async def baba(self, ctx):
        """Spielt die Playlist aus BABA_PLAYLIST_URL (.env) ab – einfach !baba und los."""
        if not config.BABA_PLAYLIST_URL:
            await ctx.send(t("error.baba_unset"))
            return
        await ctx.invoke(self.p, eingabe=config.BABA_PLAYLIST_URL)

