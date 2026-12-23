"""Voice-Lifecycle und Now-Playing-UI für MusicCommands.

Zwei Mixins, per Mehrfachvererbung in MusicCommands eingebunden:

- VoiceLifecycleMixin — Pflege der Voice-Verbindung: Idle-/Auto-Leave-Timer,
  der 1006-Reconnect-Watchdog und der on_voice_state_update-Listener, der bei
  leerem Channel den Auto-Leave-Timer startet.
- PlaybackUiMixin — Now-Playing-Anzeige: der 5-Sekunden-Progress-Loop, das
  Finalisieren des Balkens am Songende sowie die Pause-/Resume-Buchführung.

Beide greifen auf denselben Instanz-State zu, der in cogs/music.py angelegt und
verwaltet wird (u. a. self.current_track, self.now_playing_msg,
self.now_playing_view, self._track_generation, self.track_start_time,
self.idle_leave_task, self.auto_leave_task, self._last_ctx, self.is_radio),
sowie auf dort definierte Kern-Methoden (self.play_next, self._stop_for_advance,
self._progress_bar). Die Loops werden von cog_load/cog_unload in cogs/music.py
gestartet und gestoppt.
"""

import asyncio
import datetime
import time
from dataclasses import dataclass

import discord
from discord.ext import commands, tasks

from utils.logger import logger
from utils.i18n import t
from views.music_controls import retired_card
from utils.voice import connect_voice, dead_voice_poller, disconnect_voice, stop_playback

# Ab so vielen Sekunden Funkstille gilt ein Gateway-Reconnect als echter
# Abbruch. Discord schickt alle ~41 s ein Heartbeat-ACK, discord.py gibt nach
# 60 s Stille auf ("Shard ID None has stopped responding"). Die Schwelle liegt
# dazwischen: Den routinemäßigen Reconnect, den Discord etwa stündlich
# verlangt, erreicht sie nie – der läuft ohne Tonausfall und soll das bleiben.
GATEWAY_ZOMBIE_SECONDS = 50
# Bestätigung des Voice-Abmeldens: ein verwaister Client (nach neuer Gateway-
# Sitzung) bekommt sie nie – discord.py würde sonst 30 s darauf warten.
HEAL_DISCONNECT_TIMEOUT = 5.0
# Edits an Nachrichten, die älter als eine Stunde sind, drosselt Discord in
# einem eigenen, engeren Bucket (live gemessen 28.11.2026: ein Edit alle ~6 s,
# jeder 5-s-Tick lief erst in einen 429). Trifft Karten nach langer Pause und
# Songs über eine Stunde. Schwelle mit Puffer, Takt mit Abstand zum Limit.
NP_OLD_CARD_SECONDS = 55 * 60
NP_OLD_CARD_EDIT_INTERVAL = 15.0


@dataclass
class FrozenPlayback:
    """Was vor einem Neuaufbau der Sprachverbindung lief (_freeze_playback)."""
    was_active: bool
    was_paused: bool
    radio: tuple | None
    restart_track: bool = False
    resume_at: tuple | None = None   # (Titel, Sekunde) für die Chat-Meldung


class VoiceLifecycleMixin:
    # Klassen-Defaults: play_next liest beide auch auf Instanzen, die nicht
    # über __init__ gebaut wurden (Tests mit __new__).
    _voice_healing = False
    _current_seek_offset = 0
    _heal_task = None
    # Voice-Client, für den auto_leave_task läuft (on_voice_state_update).
    _auto_leave_vc = None

    async def _auto_leave(self, voice_client):
        """Verlässt den Channel nach AUTO_LEAVE_SECONDS wenn kein User mehr drin ist."""
        await asyncio.sleep(self.AUTO_LEAVE_SECONDS)
        if voice_client.is_connected():
            # Der Bot kann inzwischen umgezogen sein (!j, verschoben). Das
            # Voice-Event dazu gehört ihm selbst und bricht den Timer nicht ab.
            if any(not m.bot for m in voice_client.channel.members):
                logger.info("[Auto-Leave] Im aktuellen Channel hört jemand zu – bleibe.")
                return
            self.queue.clear()
            self.is_playing = False
            self.current_track = None
            if voice_client.is_playing() or voice_client.is_paused():
                self._stop_for_advance(voice_client)
            await disconnect_voice(voice_client)
            if self.text_channel:
                await self.text_channel.send(t("misc.auto_leave"))
            logger.info("[Auto-Leave] Channel verlassen – keine User mehr.")

    def _cancel_idle_timer(self):
        """Stoppt den Idle-Timer – aufgerufen sobald wieder Audio läuft."""
        if self.idle_leave_task and not self.idle_leave_task.done():
            self.idle_leave_task.cancel()
        self.idle_leave_task = None

    def _start_idle_timer(self, voice_client):
        """(Re)startet den Idle-Timer. Bei anhaltender Stille verlässt der Bot
        später den Channel, damit Discord die Verbindung nicht mit 1006 dropt."""
        self._cancel_idle_timer()
        self.idle_leave_task = asyncio.create_task(self._idle_leave(voice_client))

    async def _idle_leave(self, voice_client):
        """Verlässt den Channel nach IDLE_LEAVE_SECONDS ohne Wiedergabe."""
        await asyncio.sleep(self.IDLE_LEAVE_SECONDS)
        # Nur gehen wenn wirklich noch nichts läuft (Autoplay/neuer Song hätte
        # den Timer längst via _cancel_idle_timer abgeräumt – doppelte Sicherung).
        if (
            voice_client.is_connected()
            and not self.is_radio
            and not voice_client.is_playing()
            and not voice_client.is_paused()
        ):
            self.queue.clear()
            self.is_playing = False
            self.current_track = None
            await disconnect_voice(voice_client)
            if self.text_channel:
                await self.text_channel.send(t("misc.idle_leave"))
            logger.info("[Auto-Leave] Channel verlassen – zu lange inaktiv (Idle).")

    @tasks.loop(seconds=30)
    async def _voice_watchdog(self):
        """Sicherheitsnetz gegen den 1006-Reconnect-Bug.

        Wenn Discord die Voice-Verbindung während eines Songs dropt (Code 1006),
        reconnectet discord.py automatisch – aber die Wiedergabe bleibt manchmal
        stehen (Queue voll, doch is_playing False). Hängt dieser Zustand über
        zwei Ticks (~60 s) an, wird der nächste Song neu gestartet. Zwei Ticks,
        damit normale Track-Übergänge (Sekundenbereich) nicht fälschlich greifen.

        Zusätzlich: Ist die Sprachverbindung selbst tot (Poller-Task von
        discord.py gestorben), wird sie neu aufgebaut – siehe dead_voice_poller.
        """
        if not (self._heal_task and not self._heal_task.done()):
            for dead_vc in list(getattr(self.bot, "voice_clients", [])):
                grund = dead_voice_poller(dead_vc)
                if grund:
                    logger.warning(f"[Voice] Sprachverbindung tot ({grund}) – baue neu auf.")
                    self._schedule_voice_heal([dead_vc], "nach totem Voice-Poller")
                    return
        ctx = self._last_ctx
        vc = ctx.voice_client if ctx else None
        stuck = (
            vc is not None
            and vc.is_connected()
            and not self.is_radio
            and bool(self.queue)
            and not self.is_playing
            and not vc.is_playing()
            and not vc.is_paused()
            and not self._stopped_by_user
            and self._playback_done.is_set()
        )
        if not stuck:
            self._stuck_ticks = 0
            return
        self._stuck_ticks += 1
        if self._stuck_ticks >= 2:
            self._stuck_ticks = 0
            logger.info("[Voice] Wiedergabe nach Reconnect hängen geblieben – setze fort.")
            self._claim_start()
            try:
                await self.play_next(ctx)
            except Exception as e:
                self.is_playing = vc.is_playing()   # sonst griffe der Watchdog nie wieder
                logger.warning(f"[Voice] Watchdog-Restart fehlgeschlagen: {e}")

    @_voice_watchdog.before_loop
    async def _before_voice_watchdog(self):
        await self.bot.wait_until_ready()

    # --- Voice-Reparatur nach Gateway-Abbruch --------------------------------
    #
    # Fällt die Verbindung zu Discord kurz weg, baut discord.py das Gateway
    # selbst wieder auf – die Sprachverbindung bleibt aber als Zombie zurück:
    # sie gilt als verbunden, der Player "spielt", es kommt kein Ton an. Nach
    # einer komplett neuen Sitzung (statt Resume) leert discord.py sogar die
    # Liste der Voice-Clients, der alte läuft verwaist weiter. Der Watchdog
    # oben sieht davon nichts, weil formal ja gespielt wird.

    @commands.Cog.listener()
    async def on_socket_raw_receive(self, _msg):
        """Jedes Gateway-Paket (auch das Heartbeat-ACK) – für die Stille-Messung."""
        self._gw_last_recv = time.monotonic()

    @commands.Cog.listener()
    async def on_disconnect(self):
        """Merkt sich, ob das Gateway vorher tot still war und welche Voice-
        Clients es gab. Feuert bei jedem Fehlversuch erneut – deshalb nur
        ergänzen, nie überschreiben: nach einer neuen Sitzung ist die Liste
        der Voice-Clients bereits leer."""
        silent = time.monotonic() - self._gw_last_recv
        if silent >= GATEWAY_ZOMBIE_SECONDS:
            self._gw_zombie = True
        for vc in self.bot.voice_clients:
            self._heal_candidates.setdefault(vc.guild.id, vc)
        logger.info(f"[Gateway] Verbindung getrennt ({silent:.0f}s ohne Paket).")

    @commands.Cog.listener()
    async def on_resumed(self):
        zombie, self._gw_zombie = self._gw_zombie, False
        candidates, self._heal_candidates = self._heal_candidates, {}
        logger.info("[Gateway] Sitzung fortgesetzt.")
        if zombie and candidates:
            self._schedule_voice_heal(candidates.values(), "nach Gateway-Abbruch")

    @commands.Cog.listener()
    async def on_ready(self):
        first, self._gw_ready_seen = not self._gw_ready_seen, True
        self._gw_zombie = False
        candidates, self._heal_candidates = self._heal_candidates, {}
        if first:
            return
        # Neue Sitzung: discord.py hat seine Voice-Clients vergessen – jeder
        # alte ist verwaist, egal wie lange das Gateway vorher still war.
        logger.info("[Gateway] Neue Sitzung nach Reconnect.")
        if candidates:
            self._schedule_voice_heal(candidates.values(), "nach neuer Gateway-Sitzung")

    def _schedule_voice_heal(self, old_vcs, reason):
        if self._heal_task and not self._heal_task.done():
            return
        self._heal_task = asyncio.create_task(self._heal_voice(list(old_vcs), reason))

    async def _heal_voice(self, old_vcs, reason):
        # Spricht der DM gerade, dessen Wiedergabe nicht abschneiden – sie ist
        # auf dem Zombie-Client ohnehin stumm und endet von selbst.
        for _ in range(120):
            if not getattr(self.bot, "dm_speaking", False):
                break
            await asyncio.sleep(0.5)
        for old_vc in old_vcs:
            try:
                await self._heal_one(old_vc, reason)
            except Exception as e:
                logger.warning(f"[Voice] Neuaufbau {reason} fehlgeschlagen: {type(e).__name__}: {e}")

    async def _heal_one(self, old_vc, reason):
        """Alte Verbindung abbauen, neu verbinden, an der Hörposition weiterspielen."""
        channel = self.bot.get_channel(old_vc.channel.id)   # frisches Objekt aus dem Cache
        if channel is None:
            logger.warning(f"[Voice] Neuaufbau {reason} nicht möglich – Channel nicht mehr da.")
            return

        self._voice_healing = True
        try:
            frozen = self._freeze_playback(old_vc)
            await self._wait_frozen(frozen)
            await self._reconnect_voice(channel, old_vc)
        finally:
            self._voice_healing = False

        logger.info(f"[Voice] Sprachverbindung {reason} neu aufgebaut: {channel.name}")
        self.bot.dispatch("voice_rebuilt")   # VoiceListen hängt den Empfänger neu an

        ctx = self._last_ctx
        if ctx is None:
            return
        # Sonst repariert der Bot still, und niemand weiß, wie oft das passiert.
        try:
            if frozen.resume_at:
                mins, secs = divmod(frozen.resume_at[1], 60)
                await ctx.send(t("status.voice_rebuilt_track", pos=f"{mins}:{secs:02d}",
                                 title=frozen.resume_at[0]), delete_after=120)
            else:
                await ctx.send(t("status.voice_rebuilt"), delete_after=120)
        except Exception:
            pass
        await self._resume_frozen(frozen, ctx)

    # --- Bausteine für einen Neuaufbau (Reparatur, Rauswurf-Schutz) ---------
    # Aufrufer setzen _voice_healing davor, damit after_playing des alten
    # Clients nicht den nächsten Song startet.

    def _freeze_playback(self, vc):
        """Hält fest, was lief, und stoppt es – synchron, ohne await, damit kein
        after_playing dazwischenkommt. Der laufende Song wandert wie bei !seek
        mit seiner Position vorn in die Queue."""
        was_active = vc is not None and (vc.is_playing() or vc.is_paused())
        frozen = FrozenPlayback(
            was_active=was_active,
            was_paused=vc is not None and vc.is_paused(),
            radio=(self.radio_stream_url, self.radio_station_name) if self.is_radio else None,
        )
        if frozen.radio:
            # after_radio startet ohne is_radio keinen eigenen Reconnect.
            self.is_radio = False
            if was_active:
                stop_playback(vc)
        elif was_active and self.current_track:
            url, title, *_ = self.current_track
            pos = self._current_seek_offset + (self._elapsed_seconds() or 0)
            self._seek_offset = max(0, int(pos) - 1)   # 1 s Überlappung
            self._seek_offset_url = url
            self._restart_url = url     # Fortsetzung, kein zweiter Play-Count
            frozen.resume_at = (title, int(pos))
            self.current_track = None   # kein Doppel-Insert durch die Loop-Logik
            self.queue.appendleft((url, title))
            frozen.restart_track = True
            self._stop_for_advance(vc)
        return frozen

    def _drop_frozen(self, frozen):
        """Doch kein Neuaufbau: den vorn eingereihten Song wieder entfernen."""
        if frozen.restart_track and self.queue:
            self.queue.popleft()
            self._seek_offset = 0
            self._seek_offset_url = None
            self._restart_url = None
        self.is_playing = False

    async def _wait_frozen(self, frozen):
        if frozen.was_active:
            # after_playing einmal durchlaufen lassen – sein play_next
            # prallt am Reparatur-Flag ab.
            await self._wait_playback_done()
            await asyncio.sleep(0.2)

    async def _reconnect_voice(self, channel, old_vc=None):
        for vc in {old_vc, channel.guild.voice_client} - {None}:
            try:
                await asyncio.wait_for(disconnect_voice(vc, force=True, forget=False),
                                       timeout=HEAL_DISCONNECT_TIMEOUT)
            except Exception:
                pass
        # Brach das Abmelden im Timeout ab, steht der alte Client noch in
        # discord.pys Liste – connect() würde "Already connected" werfen.
        stale = channel.guild.voice_client
        if stale is not None:
            stale.cleanup()
        await connect_voice(channel)

    async def _resume_frozen(self, frozen, ctx):
        if frozen.radio:
            await self._play_radio_stream(ctx, *frozen.radio)
        elif frozen.restart_track or (self.queue and self.is_playing):
            self.is_playing = True
            await self.play_next(ctx)
            vc = ctx.voice_client
            if frozen.was_paused and vc and vc.is_playing():
                vc.pause()
                self._mark_paused()
                self.is_playing = False
                self._stopped_by_user = True

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        """Startet den Auto-Leave-Timer wenn alle User den Channel verlassen haben."""
        if member.bot:
            return
        voice_client = member.guild.voice_client
        if not voice_client:
            return

        humans = [m for m in voice_client.channel.members if not m.bot]
        if len(humans) == 0:
            # Alle weg – Timer starten. Ein laufender Timer läuft weiter: das
            # Event feuert für jede Voice-Änderung auf dem Server (auch Mute
            # oder Wechsel in fremden Channels) – ein Neustart bei jedem Event
            # schöbe das Verlassen auf einem belebten Server endlos hinaus.
            # Nur ein Timer für einen früheren Voice-Client (nach Neuaufbau der
            # Verbindung) wird ersetzt – der ginge sonst ins Leere.
            running = self.auto_leave_task is not None and not self.auto_leave_task.done()
            if running and self._auto_leave_vc is voice_client:
                return
            if running:
                self.auto_leave_task.cancel()
            self._auto_leave_vc = voice_client
            self.auto_leave_task = asyncio.create_task(self._auto_leave(voice_client))
            logger.info("[Auto-Leave] Channel leer – starte 5-Minuten-Timer.")
        else:
            # Jemand ist (wieder) da – Timer abbrechen
            if self.auto_leave_task and not self.auto_leave_task.done():
                self.auto_leave_task.cancel()
                self.auto_leave_task = None


class PlaybackUiMixin:
    _np_last_edit_at = 0.0   # monotonic-Zeitstempel des letzten Balken-Edits (Drossel für alte Karten)

    @staticmethod
    def _np_card_is_old(msg) -> bool:
        """True, wenn Discord Edits an dieser Nachricht schon eng drosselt (älter als ~1 h)."""
        created = getattr(msg, "created_at", None)
        if not isinstance(created, datetime.datetime):
            return False
        return (discord.utils.utcnow() - created).total_seconds() >= NP_OLD_CARD_SECONDS

    def _elapsed_seconds(self):
        """Abgespielte Sekunden des aktuellen Songs, Pausen herausgerechnet."""
        if self.track_start_time is None:
            return None
        now = time.monotonic()
        paused = self._np_paused_total
        if self._np_paused_at is not None:
            paused += now - self._np_paused_at
        return max(0.0, now - self.track_start_time - paused)

    def _mark_paused(self):
        """Pause-Beginn merken (idempotent), damit der Balken einfriert."""
        if self._np_paused_at is None:
            self._np_paused_at = time.monotonic()

    def _mark_resumed(self):
        """Pausendauer aufsummieren, damit der Balken nicht vorspringt."""
        if self._np_paused_at is not None:
            self._np_paused_total += time.monotonic() - self._np_paused_at
            self._np_paused_at = None

    async def _retire_np_message(self, msg, title=None):
        """Baut eine Now-Playing-Nachricht auf eine reine Textzeile zurück:
        Embed und Buttons weg – **nur der aktuelle Song behält seine Karte**.

        Einziger Rückbau-Pfad; jede Stelle, die eine Karte hinter sich lässt
        (Trackwechsel, Queue-Ende, Radio-Übernahme, 429-Abschaltung), geht hier
        durch. Der Inhalt darf dabei nie leer werden: eine Nachricht ohne Text,
        Embed und Anhang lehnt Discord mit 400 ab – der Rückbau schlüge still
        fehl und die alte Karte bliebe samt Buttons stehen.

        Ausnahme: Die Karte eines übersprungenen Songs (_skipped_np_msg, gesetzt
        von !s/⏭) wird gelöscht statt zurückgebaut.
        """
        if msg is None:
            return
        if msg is self._skipped_np_msg:
            # Übersprungener Song (!s, ⏭): Karte ganz löschen statt Textzeile.
            self._skipped_np_msg = None
            try:
                await msg.delete()
                return
            except Exception:
                pass   # Löschen gescheitert (Rechte?) → wenigstens zur Textzeile
        try:
            # V2-Karte: content/embed sind tabu, das Flag bleibt – Rückbau
            # über ein Layout mit nur einer Textzeile.
            await msg.edit(view=retired_card(title))
        except Exception:
            pass   # Nachricht schon weg oder keine Berechtigung – egal

    async def _retire_active_card(self):
        """Baut die aktive Karte sofort zurück (!clear, ❌) – anders als beim
        natürlichen Queue-Ende, nach dem sie stehen bleibt. Gilt auch für einen
        Radiosender. Die Referenzen werden vor dem await gekappt – kommt das
        Queue-Ende danach noch, findet es keine Karte mehr."""
        msg, title = self.now_playing_msg, self._np_title
        self.now_playing_msg = None
        self.now_playing_view = None
        self._np_title = None
        await self._retire_np_message(msg, title)

    async def _finalize_progress_bar(self):
        """Setzt Balken + Dauer der aktuellen Nachricht ans Ende (100 %).

        Wird beim natürlichen Songende aufgerufen, damit die stehenbleibende
        Karte nicht bei z. B. '3:43 / 3:45' einfriert, sondern auf '🔘 ganz
        rechts, 3:45 / 3:45' springt.
        """
        msg, view = self.now_playing_msg, self.now_playing_view
        if not (msg and view and self.current_track):
            return
        duration = self.current_track[2]
        bar = self._progress_bar(duration, duration)   # elapsed == total → 🔘 ganz rechts
        if not bar or bar == self._np_last_desc:
            return
        view.set_body(bar)
        try:
            await msg.edit(view=view)
            self._np_last_desc = bar
        except Exception:
            pass

    @tasks.loop(seconds=5)   # 5-s-Takt gegen 429-Rate-Limits; 21 Balken-Schritte bleiben
    async def _progress_loop(self):
        """Aktualisiert den Fortschrittsbalken in der aktuellen Now-Playing-Nachricht."""
        msg, view = self.now_playing_msg, self.now_playing_view
        if not (msg and view and self.current_track and self.is_radio is False):
            return
        # Nur editieren, wenn wirklich etwas läuft: is_playing ODER pausiert
        # (der Pause-Button setzt is_playing=False, der Balken soll aber das
        # ⏸-Präfix noch bekommen). Zusätzlich muss der Voice-Client den Track
        # tatsächlich spielen/pausiert haben – tote Tracks editieren wir nie.
        if not self.is_playing and self._np_paused_at is None:
            return
        vc = self._last_ctx.voice_client if self._last_ctx else None
        if not vc or not (vc.is_playing() or vc.is_paused()):
            return
        duration = self.current_track[2]
        elapsed = self._elapsed_seconds()
        if elapsed is None:
            return
        bar = self._progress_bar(elapsed, duration)
        if not bar:
            return
        if self._np_paused_at is not None:   # pausiert
            bar = "⏸ " + bar
        # Buttons (Pause/Fortsetzen, Autoplay, Loop) und „Als Nächstes" angleichen –
        # auch Änderungen per Befehl oder Sprache landen so spätestens nach 5 s in der Karte.
        state_changed = view.sync_state(up_next=self._up_next_title())
        if bar == self._np_last_desc and not state_changed:   # nichts Neues → kein API-Call
            return
        # Alte Karte (lange Pause, Song über 1 h): nur den Balken seltener
        # nachziehen, sonst 429 bei jedem Tick. Zustandswechsel gehen sofort durch.
        if (not state_changed and self._np_card_is_old(msg)
                and time.monotonic() - self._np_last_edit_at < NP_OLD_CARD_EDIT_INTERVAL):
            return
        view.set_body(bar)
        try:
            self._np_last_edit_at = time.monotonic()   # vor dem await: auch ein hängender Edit zählt
            await msg.edit(view=view)        # dieselbe View → Buttons bleiben lebendig
            self._np_last_desc = bar
        except discord.RateLimited:
            self._disable_np_edits(msg)
        except discord.HTTPException as e:
            if e.status == 429:
                self._disable_np_edits(msg)
        except Exception:
            pass

    def _disable_np_edits(self, msg):
        """Rate-Limit (429): Live-Edits für diese Nachricht dauerhaft einstellen –
        einmal loggen statt still weiterzuhämmern."""
        logger.warning(
            "[Progress] 429 beim Edit der Now-Playing-Nachricht – "
            "Live-Updates für diese Nachricht deaktiviert."
        )
        if self.now_playing_msg is msg:
            # Die Nachricht nicht einfach vergessen: sonst behielte genau diese
            # Karte für immer Embed und Buttons. Sie wandert in _ended_np, der
            # nächste Track baut sie zurück. (_ended_np ist hier frei – der
            # Cleanup füllt es nur, wenn now_playing_msg gesetzt war, und
            # danach editiert der Progress-Loop nichts mehr.)
            self._ended_np = (msg, self._np_title)
            self.now_playing_msg = None
            self.now_playing_view = None
            self._np_title = None

    @_progress_loop.before_loop
    async def _before_progress_loop(self):
        await self.bot.wait_until_ready()
