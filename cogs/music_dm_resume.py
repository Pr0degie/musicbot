"""Musik nach der Sprachausgabe der DM-Bridge fortsetzen – Mixin für PlaybackMixin.

Die Bridge (cogs/dm_bridge.py) meldet Anfang und Ende jeder Sprachausgabe
(dm_speech_begin/dm_speech_end). Dazwischen und in der Ruhezeit danach ist die
Musik angehalten: solange _dm_hold gesetzt ist, steigt play_next sofort aus.
Kommt DM_RESUME_SECONDS lang kein weiteres /speak, geht es weiter – der
unterbrochene Song an der Hörposition, ein Radiosender neu (ADR 0016).
"""

import asyncio
from dataclasses import dataclass

import config
from utils.logger import logger
from utils.voice import stop_playback


@dataclass
class DmHold:
    """Was nach der Sprachausgabe weitergehen soll. Ohne radio: die Queue."""
    ctx: object = None
    radio: tuple | None = None   # (Stream-URL, Sendername)


class DmResumeMixin:
    # Klassen-Defaults für Tests, die den Cog per __new__ bauen.
    _dm_hold = None
    _dm_quiet_task = None
    # Hörpositionen unterbrochener Songs: (Queue-Eintrag, Sekunde, Neustart?).
    # Gebunden an genau dieses Tupel-Objekt, nicht an die URL: der Eintrag darf
    # in der Queue wandern oder verschwinden, ohne dass ein anderer sie erbt.
    _dm_positions = ()
    # Kontext des laufenden Senders (_last_ctx kennt nur Songs).
    _radio_ctx = None

    def _dm_blocks_music(self) -> bool:
        """True, solange die Bridge spricht oder die Ruhezeit danach läuft."""
        return getattr(self.bot, "dm_speaking", False) or self._dm_hold is not None

    # --- Aufrufe der Bridge (synchron, damit nichts dazwischenkommt) ---------

    def dm_speech_begin(self, vc) -> None:
        """Vor der Sprachausgabe (dm_speaking ist schon gesetzt): merken, was
        läuft, und es stoppen."""
        self._cancel_dm_timer()
        ctx = self._radio_ctx if self.is_radio else self._last_ctx
        if ctx is not None and ctx.voice_client is not None and ctx.voice_client is not vc:
            return      # Musik läuft auf einem anderen Server
        paused = vc.is_paused()
        active = paused or vc.is_playing()
        if self.is_radio:
            # Gilt auch zwischen zwei Reconnect-Versuchen (active False).
            station = (self.radio_stream_url, self.radio_station_name)
            self._stop_radio()          # nimmt after_radio den Reconnect
            self.current_track = None
            if active:
                stop_playback(vc)
            # Ein pausierter Sender bleibt still: ein Stream hat keine Position.
            self._dm_hold = None if paused else DmHold(ctx, station)
            self._stopped_by_user = paused
        elif active and self.current_track:
            url, title, duration = self.current_track
            position = self._dm_position(url, duration)
            self.current_track = None   # kein Doppel-Insert durch die Loop-Logik
            self._requeue_at(url, title, position, restart=True)
            # Pausiert bleibt pausiert: der Song wartet vorn in der Queue, bis
            # jemand fortsetzt – kein Anspielen nur, um wieder zu pausieren.
            self._dm_hold = None if paused else DmHold(ctx)
            self._stopped_by_user = paused
            self.is_playing = False
            logger.info(f"[DMBridge] {'Pausierter Song' if paused else 'Song'} bei {position}s angehalten: {title}")
            self._stop_for_advance(vc)
        elif self._resolving_url is not None:
            # Ein Start läuft gerade an: play_next stellt ihn am zweiten Gate zurück.
            self._hold_music(None)

    def dm_speech_end(self) -> None:
        """Nach der Sprachausgabe: die Ruhezeit beginnt (neu)."""
        self._cancel_dm_timer()
        if self._dm_hold is not None:
            self._dm_quiet_task = asyncio.create_task(self._resume_after_dm())

    # --- Anhalten --------------------------------------------------------------

    def _dm_position(self, url, duration) -> int:
        """Hörposition des laufenden Songs, 1 s Überlappung. Ein Livestream hat
        keine – er geht am Live-Punkt weiter."""
        if (getattr(self.dl, "_url_cache", {}).get(url) or {}).get("is_live"):
            return 0
        position = max(0, int(self._current_seek_offset + (self._elapsed_seconds() or 0)) - 1)
        return min(position, max(0, duration - 2)) if duration else position

    def _requeue_at(self, url, title, position, restart):
        """Song vorn einreihen und seine Position merken. restart: er wurde
        schon gezählt, die Fortsetzung zählt nicht erneut für !score."""
        entry = (url, title)
        self.queue.appendleft(entry)
        # Positionen von Songs, die nicht mehr in der Queue liegen, fallen weg.
        kept = [p for p in self._dm_positions if any(p[0] is queued for queued in self.queue)]
        self._dm_positions = [*kept, (entry, position, restart)]

    def _take_dm_position(self, entry):
        """(Sekunde, Neustart?) für den gerade entnommenen Queue-Eintrag, sonst None."""
        for held in self._dm_positions:
            if held[0] is entry:
                self._dm_positions = [p for p in self._dm_positions if p is not held]
                return held[1], held[2]
        return None

    def _hold_music(self, ctx):
        """play_next wollte starten, darf aber nicht: nach der Ruhezeit nachholen.
        Wer einen Song startet, löst damit einen unterbrochenen Sender ab."""
        self._dm_hold = DmHold(ctx)
        self._stopped_by_user = False

    def _cancel_dm_resume(self) -> bool:
        """!stop/!x in der Ruhezeit: die Musik soll still bleiben. False, wenn
        nichts zum Fortsetzen anstand."""
        if self._dm_hold is None:
            return False
        self._cancel_dm_timer()
        self._dm_hold = None
        self._stopped_by_user = True
        return True

    def _cancel_dm_timer(self):
        if self._dm_quiet_task is not None:
            self._dm_quiet_task.cancel()
            self._dm_quiet_task = None

    # --- Fortsetzen --------------------------------------------------------------

    async def _resume_after_dm(self):
        await asyncio.sleep(config.DM_RESUME_SECONDS)
        while self._voice_healing:      # der Neuaufbau tauscht gerade den Voice-Client
            await asyncio.sleep(0.5)
        # Ab hier darf dm_speech_begin den Start nicht mehr abbrechen – ein
        # /speak während des Auflösens fängt das zweite Gate in play_next ab.
        self._dm_quiet_task = None
        hold, self._dm_hold = self._dm_hold, None
        if hold is None or self._resolving_url is not None:
            return                      # der laufende Start spielt von selbst weiter
        ctx = hold.ctx or self._last_ctx
        vc = ctx.voice_client if ctx else None
        if vc is None or not vc.is_connected():
            logger.info("[DMBridge] Musik nicht fortgesetzt – kein Voice-Channel mehr.")
            return
        if self._stopped_by_user or self.is_radio or vc.is_playing() or vc.is_paused():
            return                      # inzwischen gestoppt oder etwas anderes gestartet
        logger.info("[DMBridge] Sprachausgabe vorbei – Musik geht weiter.")
        try:
            if hold.radio:
                await self._play_radio_stream(ctx, *hold.radio)
            else:
                self.is_playing = True
                await self.play_next(ctx)
        except Exception as e:
            self.is_playing = vc.is_playing()   # sonst griffe der Watchdog nie wieder
            logger.warning(f"[DMBridge] Musik ließ sich nicht fortsetzen: {type(e).__name__}: {e}")
