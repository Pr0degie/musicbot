"""Prefetch – Mixin für Downloader.

Lädt den nächsten Queue-Song (prefetch_next) bzw. den nächsten Autoplay-Song
(prefetch_autoplay) still im Hintergrund. Jeder Download steht in der
In-Flight-Registry (ADR 0002). Alle Downloads über self.ydl laufen
sequenziell unter _download_lock(), weil yt_dlp nicht thread-safe ist.
"""
import asyncio

from utils.logger import logger
from utils.text import clean_title
from utils.autoplay import choose_autoplay_candidate, entry_url, select_autoplay_candidates, yt_video_id
from cogs.downloader_progressive import streams_only

# So lange wartet prefetch_autoplay auf den Download des gewählten Songs.
# Danach gibt nur der Aufrufer auf – der Download selbst läuft weiter.
AUTOPLAY_DOWNLOAD_TIMEOUT = 120.0


class PrefetchMixin:
    # Serialisiert alle yt_dlp-Downloads über die geteilte Haupt-Instanz
    # self.ydl (Queue-Prefetch, Autoplay-Prefetch, Download-Fallback):
    # yt_dlp ist nicht thread-safe, und ein adoptierter (vom Aufrufer
    # gecancelter, aber weiterlaufender) Download darf nie parallel zu einem
    # frisch gekickten laufen. Lazy angelegt (Tests via __new__), Zugriff
    # über _download_lock().
    _prefetch_dl_lock = None

    def _download_lock(self) -> asyncio.Lock:
        """Der eine Lock, unter dem jeder Download über self.ydl läuft."""
        if self._prefetch_dl_lock is None:
            self._prefetch_dl_lock = asyncio.Lock()
        return self._prefetch_dl_lock

    async def prefetch_next(self, queue, idx: int = 0):
        """Lädt Song an Position idx der Queue still im Hintergrund herunter.

        Der eigentliche Download läuft als eigener Task pro URL, der auch in
        der In-Flight-Registry steht: resolve_track wartet damit nur auf die
        konkret gebrauchte URL statt auf den Sammel-Task des Aufrufers, und
        ein Cancel des Aufrufers (play_next, !clear, Queue-Umbau) killt den
        Worker-Thread nicht mitten im Schreiben – der Download wird adoptiert,
        läuft zu Ende und deregistriert sich erst dann selbst (ADR 0002).
        """
        if len(queue) <= idx:
            return
        url, title = queue[idx]  # Peek – nicht aus der Queue entfernen
        if self.progressive_task_for(url) is not None:
            # Läuft bereits progressiv → nie zwei Downloads auf dieselbe Datei
            # (das .part-Rename des Prefetch liefe gegen die offene FFmpeg-Datei).
            logger.info(f"[Prefetch] Übersprungen – läuft bereits progressiv: {title}")
            return
        worker = asyncio.create_task(self._prefetch_one(url, title))
        if self._register_inflight(url, "Queue-Prefetch", title, task=worker) is not None:
            # Anderer Pfad schreibt diese URL bereits – kein zweiter Writer.
            # Der Worker hat noch keine Zeile ausgeführt → sauber abbrechen.
            worker.cancel()
            return
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            if not worker.done():
                logger.info(f"[Prefetch] Aufrufer abgebrochen – laufender Download wird adoptiert und läuft zu Ende: {title}")
            raise
        except Exception:
            pass  # Fehler hat _prefetch_one bereits geloggt – Prefetch ist nie fatal

    async def _prefetch_one(self, url: str, title: str):
        """Der eigentliche Prefetch-Download einer URL (siehe prefetch_next).
        Deregistriert sich erst im finally – solange der Worker-Thread
        schreibt, meldet die Registry also einen lebenden Writer."""
        try:
            info, filename = await self._prefetch_target(url, title)
            if filename is None:
                return  # wird gestreamt
            # Leiche eines gescheiterten progressiven Downloads → erst weg,
            # sonst hält yt_dlp die Datei für fertig. Blockiert (FFmpeg liest
            # noch) → diesen Prefetch auslassen.
            if not self._remove_corpse(filename):
                return
            if filename.exists():
                logger.info(f"[Prefetch] Bereits im Cache: {filename.name}")
                return
            # Lock statt Task-Reihenfolge: auch ein adoptierter Download
            # (Aufrufer gecancelt, Worker läuft weiter) bleibt so garantiert
            # der einzige aktive yt_dlp-Download (nicht thread-safe).
            async with self._download_lock():
                if filename.exists():
                    logger.info(f"[Prefetch] Bereits im Cache: {filename.name}")
                    return
                logger.info(f"[Prefetch] Lade vor: {info.get('title', title)}")
                await asyncio.to_thread(self.ydl.download, [info.get("webpage_url") or url])
            logger.info(f"[Prefetch] Fertig: {filename.name}")
            await self.cleanup_downloads()
        except asyncio.TimeoutError:
            logger.warning(f"[Prefetch] Timeout für: {title}")
        except Exception as e:
            # Prefetch-Fehler sind nicht fatal – resolve_track lädt im Zweifelsfall selbst.
            logger.warning(f"[Prefetch] Vorladen fehlgeschlagen für: {title}: {e}")
        finally:
            self._inflight_done(url, asyncio.current_task())

    async def _prefetch_target(self, url: str, title: str):
        """Metadaten und Zieldatei für _prefetch_one: (info, filename).
        filename ist None für Tracks, die gestreamt statt geladen werden
        (streams_only). Fehler fängt _prefetch_one."""
        info = self._usable_cached_info(url)   # abgelaufen (CACHE_TTL) = Cache-Miss
        if info is not None:
            logger.info(f"[Prefetch] Metadaten aus Cache: {title}")
        else:
            info = await self._fetch_info(url)
        if streams_only(info):
            logger.info(f"[Prefetch] Übersprungen – {info.get('title', title)} wird gestreamt")
            return info, None
        try:
            return info, self._target_path(info)
        except Exception:
            # Kaputter/reduzierter Cache-Eintrag → verwerfen, frisch
            # extrahieren (Cache-Miss-Pfad). Schlägt auch das fehl, fängt
            # der except in _prefetch_one – Prefetch-Fehler sind nie fatal.
            self.invalidate(url)
            info = await self._fetch_info(url)
            if streams_only(info):
                return info, None
            return info, self._target_path(info)

    async def prefetch_autoplay(self, ref_url, ref_title, recently_played, recently_played_titles=()):
        """Sucht + lädt nächsten Autoplay-Song im Hintergrund.

        Returns: (url, title) bei Erfolg, None bei Fehler/kein Ergebnis.
        Der Caller entscheidet ob der Song in die Queue kommt (autoplay_enabled-Check).
        """
        fetch_url = self._autoplay_query(ref_url, ref_title)
        logger.info(f"[Autoplay Prefetch] Starte Hintergrundsuche für: {ref_title!r}")

        try:
            picked = await self._pick_autoplay(
                fetch_url, ref_url, ref_title, recently_played, recently_played_titles)
            if picked is None:
                return None
            url, title = picked

            logger.info(f"[Autoplay Prefetch] Lade vor: {title}")
            # Eigener Task für den Download, der auch in der Registry steht
            # (wie prefetch_next, ADR 0002): Cancel oder Timeout des Aufrufers
            # beenden den Worker-Thread nicht – der Download läuft zu Ende und
            # bleibt bis dahin als Writer registriert.
            worker = asyncio.create_task(self._download_autoplay(url, title))
            # Scheitert ein verwaister Worker, holt niemand seine Exception ab.
            worker.add_done_callback(lambda done: done.cancelled() or done.exception())
            existing = self._register_inflight(url, "Autoplay-Prefetch", title, task=worker)
            if existing is not None:
                # Anderer Pfad schreibt diese URL bereits – dessen Ende abwarten
                # statt parallel zu laden; der Song wird trotzdem eingereiht.
                # Der Worker hat noch keine Zeile ausgeführt → sauber abbrechen.
                worker.cancel()
                await self._settle(existing[0], timeout=AUTOPLAY_DOWNLOAD_TIMEOUT)
                return url, title
            try:
                await asyncio.wait_for(asyncio.shield(worker), timeout=AUTOPLAY_DOWNLOAD_TIMEOUT)
            except asyncio.CancelledError:
                if not worker.done():
                    logger.info(f"[Autoplay Prefetch] Aufrufer abgebrochen – laufender Download läuft zu Ende: {title}")
                raise
            return url, title

        except asyncio.TimeoutError:
            logger.warning("[Autoplay Prefetch] Timeout – play_next fällt auf normales autoplay() zurück")
            return None
        except Exception as e:
            logger.warning(f"[Autoplay Prefetch] Fehler: {e}")
            return None

    @staticmethod
    def _autoplay_query(ref_url, ref_title) -> str:
        """yt_dlp-Anfrage für die Autoplay-Suche: der YouTube-Mix zum
        Referenz-Video, ohne Video-ID eine Titelsuche."""
        yt_id = yt_video_id(ref_url)
        if yt_id:
            return f"https://www.youtube.com/watch?v={yt_id}&list=RD{yt_id}"
        return f"ytsearch5:{ref_title}" if ref_title else "ytsearch5:top music"

    async def _pick_autoplay(self, fetch_url, ref_url, ref_title, recently_played, recently_played_titles):
        """Sucht Kandidaten und wählt einen aus. Returns (url, title) oder
        None, wenn kein Eintrag nutzbar ist."""
        info = await self.extract_info_async(fetch_url, "autoplay")
        entries = (info.get("entries") or []) if info else []

        candidates = select_autoplay_candidates(
            entries, ref_url, recently_played, recently_played_titles, ref_title=ref_title
        )
        if not candidates:
            logger.warning("[Autoplay Prefetch] Keine nutzbaren Einträge")
            return None

        chosen = choose_autoplay_candidate(candidates)
        return entry_url(chosen), clean_title(chosen.get("title", "Unbekannt"))

    async def _download_autoplay(self, url: str, title: str):
        """Der eigentliche Autoplay-Download (eigener Task, siehe
        prefetch_autoplay): lädt den gewählten Song, cached sein Info-Dict
        und stößt den Cleanup an. Deregistriert sich erst im finally –
        solange der Worker-Thread schreibt, meldet die Registry also einen
        lebenden Writer."""
        try:
            # extract_info(download=True) lädt die Datei herunter UND gibt das volle
            # Info-Dict zurück (inkl. ext, webpage_url). Das flache Entry aus autoplay_ydl
            # hat diese Felder nicht – prepare_filename() und info["webpage_url"] in
            # resolve_track() würden sonst fehlschlagen. Ohne eigenes Timeout: der
            # Thread ließe sich ohnehin nicht abbrechen, yt_dlps socket_timeout
            # begrenzt hängende Verbindungen.
            # Vorher die Metadaten: ein langes Video oder ein Livestream wird nur
            # gestreamt. Der Download wäre umsonst und hielte den Lock (beim
            # Livestream endlos); eingereiht wird der Song trotzdem.
            info = self._usable_cached_info(url) or await self._fetch_info(url)
            if streams_only(info):
                logger.info(f"[Autoplay Prefetch] Kein Download – {title} wird gestreamt")
                return
            async with self._download_lock():
                full_info = await asyncio.to_thread(self.ydl.extract_info, url, download=True)
            if full_info:
                full_info = self._store_info(url, full_info)
            logger.info(f"[Autoplay Prefetch] Fertig: {title}")
            # Der frisch geladene Song hängt noch nicht in der Queue (macht der
            # Caller) → seine Datei explizit vor dem Cleanup schützen.
            just_downloaded = None
            if full_info:
                try:
                    just_downloaded = self._target_path(full_info)
                except Exception:
                    pass
            await self.cleanup_downloads(extra_protected=just_downloaded)
        finally:
            self._inflight_done(url, asyncio.current_task())
