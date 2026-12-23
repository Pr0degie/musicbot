import re
import uuid
from collections import deque
import config
import discord
from discord.ui import ActionRow, Button, Container, LayoutView, MediaGallery, Section, TextDisplay, Thumbnail, View
from utils.logger import logger
from utils.tasks import spawn
from utils.voice import stop_playback
from utils.checks import check_same_voice_interaction
from utils.i18n import t
from utils.text import clean_title, link_label

# Prozessweiter Marker in jeder Button-custom_id: unterscheidet Buttons dieses
# Bot-Laufs von denen früherer Läufe. Nach einem Neustart tragen alte
# Nachrichten eine fremde BOOT_ID → StaleControlsFallback greift; Buttons des
# laufenden Prozesses matchen sein Template nie (negative lookahead unten).
BOOT_ID = uuid.uuid4().hex[:8]
_CUSTOM_ID_PREFIX = "musicctl"
# Feste Komponenten-ID der Titelzeile: StaleControlsFallback findet darüber
# in alten Karten den Titel für den Rückbau.
NP_HEADING_ID = 1
_KEEP = object()   # Sentinel: „Als Nächstes" unverändert lassen
_FAV_OFF = "☆"     # leerer Stern: Song ist (noch) kein Favorit

_YT_THUMB = re.compile(r"^https?://i\d?\.ytimg\.com/vi(?:_webp)?/([A-Za-z0-9_-]{11})/")
_YT_URL = re.compile(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})")


def compact_card_image(thumbnail, song_url=None):
    """YouTube-Thumbnail in 320×180 (`mqdefault`) für das Kartenbild, sonst None.

    Ein einzelnes Galeriebild zieht Discord höchstens bis zur Kartenbreite auf,
    eine Größe lässt sich nicht angeben – kleine Bilder bleiben aber klein. Die
    320er-Variante hält die Karte kompakt und hat, anders als `hqdefault`,
    keine schwarzen Balken."""
    for text, pattern in ((thumbnail, _YT_THUMB), (song_url, _YT_URL)):
        m = pattern.search(text) if isinstance(text, str) else None
        if m:
            return f"https://i.ytimg.com/vi/{m.group(1)}/mqdefault.jpg"
    return None


def np_heading(title, info) -> str:
    """Titelzeile der Now-Playing-Karte eines Songs (Markdown).

    "Künstler - Titel" wird zu "Titel – Künstler" gedreht, sonst hängt der
    Uploader hinten an. Mit Seiten-URL wird der Titel ein Link."""
    if " - " in title:
        _artist, _song = title.split(" - ", 1)
        card_title = f"{_song.strip()} – {_artist.strip()}"
    elif info.get("uploader"):
        card_title = f"{title} – {info.get('uploader')}"
    else:
        card_title = title
    page = info.get("webpage_url")
    # Link-Text ohne Emojis: sonst zeigt Discord [Titel](<url>) als Rohtext
    # statt als Link (utils/text.link_label). Nur-Emoji-Titel → ohne Link.
    label = link_label(card_title)
    if page and label:
        return f"### 🎵 [{label}](<{page}>)"
    return f"### 🎵 {discord.utils.escape_markdown(card_title)}"


class MusicControlView(LayoutView):
    """Now-Playing-Karte als Components-V2-Layout samt Steuer-Buttons.

    Aufbau (ein Container in Akzentfarbe):
      Section  [Titel, Fortschrittsbalken]        → Accessory: grauer Button mit rotem ❌ (= !clear)
      MediaGallery [Video-Thumbnail 320×180]      (nur YouTube, siehe compact_card_image)
      Section  [Details, Als Nächstes]            → Accessory: ⭐ (Favorit, rechts neben der Dauer-Zeile)
        – ohne YouTube-Bild belegt das kleine Thumbnail den Accessory-Platz,
          der ⭐ steht dann allein in einer Reihe über den Steuer-Buttons
        – Radio-Karte: ohne ⭐, die Details als reiner Text
      ActionRow [Zurück, Pause/Fortsetzen, Skip, Autoplay, Loop]
      ActionRow [🎙️ Zuhören]                      (nur mit VOICE_CONTROL; grün = hört zu)

    Discord erlaubt in Embeds keine Buttons – nur das V2-Layout kann den ❌
    oben rechts in die Karte setzen. Konsequenz: Nachrichten mit V2-Flag
    tragen nie content/embeds, und das Flag lässt sich nicht mehr entfernen.
    Rückbau daher über retired_card(), nie über content=/embed=/view=None.

    Zurück ist fest rot. Die übrigen Buttons spiegeln den Zustand (Pause blau ↔ Fortsetzen grün, Autoplay
    rot = an, Loop grün = an): sync_state() gleicht sie an den Cog an und
    meldet, ob sich etwas geändert hat – der _progress_loop schickt die Karte
    dann mit. Weil der Zustand an den Buttons ablesbar ist, quittieren
    Pause/Fortsetzen/Autoplay/Loop stumm (keine ephemere Bestätigung).

    ⭐ nimmt den Song in die gemeinsame Favoritenliste auf oder entfernt ihn
    (FavoritesMixin); leerer Stern ☆ = kein Favorit, gelber ⭐ = Favorit (Button
    immer grau), stumm wie Autoplay/Loop.

    timeout=None bedeutet, dass die Buttons nie ablaufen. Klicks auf
    Nachrichten aus einem früheren Lauf beantwortet StaleControlsFallback.
    """

    def __init__(self, music_cog, ctx, song=None, *, heading="🎵", body=None,
                 details=None, up_next=None, thumbnail=None, accent=0x1db954):
        super().__init__(timeout=None)
        self.music_cog = music_cog
        self.ctx = ctx
        self.song = song  # (url, title) des Songs zu dem diese View gehört
        # custom_ids: eindeutig pro Nachricht (nonce) und pro Bot-Lauf (BOOT_ID).
        nonce = uuid.uuid4().hex[:8]

        def make(action, callback, **kwargs):
            button = Button(custom_id=f"{_CUSTOM_ID_PREFIX}:{BOOT_ID}:{nonce}:{action}", **kwargs)

            async def guarded(interaction: discord.Interaction):
                # REQUIRE_SAME_VOICE gilt für jeden Button der Karte, nicht nur
                # für die getippten Befehle (Default aus, Owner immer durch).
                if not await check_same_voice_interaction(interaction, self.ctx.voice_client):
                    return
                await callback(interaction)

            button.callback = guarded
            return button

        S = discord.ButtonStyle
        self.back = make("back", self._on_back, label=t("button.back"), style=S.danger)
        # Ein Button für Pause und Fortsetzen; Beschriftung/Farbe setzt sync_state().
        self.pause = make("pause", self._on_pause_toggle, label=t("button.pause"), style=S.primary)
        self.skip = make("skip", self._on_skip, label=t("button.skip"), style=S.secondary)
        self.autoplay_toggle = make("autoplay", self._on_autoplay, label=t("button.autoplay"), style=S.secondary)
        self.loop_toggle = make("loop", self._on_loop, label=t("button.loop"), style=S.secondary)
        # Grau mit rotem ❌: eine rot gefüllte Fläche neben dem Titel wirkt zu wuchtig.
        self.clear = make("clear", self._on_clear, emoji="❌", style=S.secondary)
        # ⭐ nur für Songs mit abspielbarer URL (nicht für Radio-Karten). Startet
        # als leerer Stern ☆; Stern und Farbe setzt sync_state().
        song_url = song[0] if song else None
        can_fav = isinstance(song_url, str) and song_url.startswith(("http://", "https://"))
        self.fav = make("fav", self._on_fav, label=_FAV_OFF, style=S.secondary) if can_fav else None
        # Sprachsteuerung an/aus – ohne VOICE_CONTROL wäre der Knopf nur eine Fehlermeldung.
        self.listen = None
        if config.VOICE_CONTROL and self._listen_cog() is not None:
            self.listen = make("listen", self._on_listen, label=t("button.listen"), style=S.secondary)

        self._heading = TextDisplay(heading, id=NP_HEADING_ID)
        self._body = TextDisplay(body) if body else None
        self._top = Section(self._heading, accessory=self.clear)
        if self._body:
            self._top.add_item(self._body)
        container = Container(self._top, accent_colour=accent)
        self._details_base, self._up_next = details, up_next
        self._details = None
        # Das Thumbnail-Accessory hat bei Discord eine feste, kleine Größe; größer
        # geht nur als Galeriebild zwischen Balken und Details.
        image = compact_card_image(thumbnail, song[0] if song else None)
        if image:
            container.add_item(MediaGallery(discord.MediaGalleryItem(image)))
        fav_placed = False
        # Nur http(s): ein Embed ignoriert eine unbrauchbare Thumbnail-URL still,
        # das V2-Layout lehnt die ganze Nachricht ab (400) – dann lieber ohne Bild.
        thumb_accessory = bool(
            not image and isinstance(thumbnail, str) and thumbnail.startswith(("http://", "https://"))
        )
        if details:
            self._details = TextDisplay(self._details_text())
            if thumb_accessory:
                container.add_item(Section(self._details, accessory=Thumbnail(thumbnail)))
            elif self.fav:
                # ⭐ rechts neben der Dauer-Zeile (User 28.11.2026) – wie das ❌ am
                # Titel, die Karte wird dadurch nicht höher.
                container.add_item(Section(self._details, accessory=self.fav))
                fav_placed = True
            else:
                container.add_item(self._details)
        if self.fav and not fav_placed:
            # Accessory-Platz belegt (kleines Vorschaubild) oder keine Details:
            # eigene Reihe, die Steuerreihe ist mit fünf Buttons voll.
            container.add_item(ActionRow(self.fav))
        container.add_item(ActionRow(
            self.back, self.pause, self.skip, self.autoplay_toggle, self.loop_toggle,
        ))
        if self.listen:
            container.add_item(ActionRow(self.listen))   # Steuerreihe ist voll (5 = Discord-Limit)
        self.add_item(container)
        self.sync_state()

    @property
    def body(self):
        return self._body.content if self._body else None

    def set_body(self, text):
        """Fortschrittsbalken-Zeile setzen; danach msg.edit(view=self)."""
        if self._body is None:
            self._body = TextDisplay(text)
            self._top.add_item(self._body)
        else:
            self._body.content = text

    def _details_text(self):
        """Details-Zeile + „Als Nächstes"."""
        lines = [self._details_base]
        if self._up_next:
            title = discord.utils.escape_markdown(self._up_next)
            if len(title) > 80:
                title = title[:79] + "…"
            lines.append(f"**{t('embed.up_next')}** {title}")
        return "\n".join(lines)

    def sync_state(self, up_next=_KEEP) -> bool:
        """Gleicht Buttons und „Als Nächstes"-Zeile an den Cog-Zustand an.

        Gibt True zurück, wenn sich etwas geändert hat – nur dann lohnt es sich,
        die Karte neu zu schicken (msg.edit(view=self))."""
        S = discord.ButtonStyle
        cog, vc = self.music_cog, self.ctx.voice_client
        playing = bool(vc and vc.is_playing())
        wanted = (
            (self.pause, t("button.pause") if playing else t("button.resume"),
             S.primary if playing else S.success),
            # Rot wie früher, als Autoplay noch ein fest roter Button war.
            (self.autoplay_toggle, t("button.autoplay"), S.danger if cog.autoplay_enabled else S.secondary),
            (self.loop_toggle, t("button.loop"), S.success if cog.loop_mode == "song" else S.secondary),
        )
        if self.listen is not None:
            wanted += ((self.listen, t("button.listen"),
                        S.success if self._listen_cog().enabled else S.secondary),)
        changed = False
        for button, label, style in wanted:
            if button.label != label or button.style != style:
                button.label, button.style = label, style
                changed = True
        if self.fav is not None:
            # Gespeichert: gelber ⭐, sonst leerer Umriss-Stern ☆ – beides auf
            # Grau, der Stern allein zeigt den Zustand. ☆ ist kein Emoji,
            # deshalb als Beschriftung statt emoji=.
            if cog._is_favorite(self.song[0]) is True:
                label, emoji = None, "⭐"
            else:
                label, emoji = _FAV_OFF, None
            if self.fav.label != label:
                self.fav.label, self.fav.emoji = label, emoji
                changed = True
        if up_next is not _KEEP:
            self._up_next = up_next
        if self._details is not None:
            text = self._details_text()
            if self._details.content != text:
                self._details.content = text
                changed = True
        return changed

    async def _push_state(self, interaction):
        """Nach einem Klick die Karte sofort nachziehen (Farben, Beschriftung).

        Ist der Klick noch unbeantwortet (stumme Umschalter), dient der Edit
        zugleich als Antwort – sonst quittiert ein defer() ohne Meldung, damit
        Discord nicht „Interaktion fehlgeschlagen" zeigt.

        Nur wenn dies noch die aktive Karte ist: hat der Klick einen neuen Song
        gestartet, ist diese Nachricht schon zur Textzeile zurückgebaut – ein
        Edit mit der View würde die alte Karte samt Buttons wiederbeleben."""
        changed = self.sync_state()
        try:
            active = self.music_cog.now_playing_msg
            edit = changed and active is not None and active.id == interaction.message.id
            if not interaction.response.is_done():
                if edit:
                    await interaction.response.edit_message(view=self)
                else:
                    await interaction.response.defer()
            elif edit:
                await interaction.message.edit(view=self)
        except Exception:
            pass   # Karte weg oder Rate-Limit – der nächste Progress-Tick holt es nach

    async def _on_pause_toggle(self, interaction: discord.Interaction):
        vc = self.ctx.voice_client
        if vc and vc.is_playing():
            await self._pause(interaction)
        else:
            await self._resume(interaction)
        await self._push_state(interaction)

    async def _on_back(self, interaction: discord.Interaction):
        """⏮: vorherigen Song noch einmal spielen; der laufende rückt direkt dahinter."""
        cog, vc = self.music_cog, self.ctx.voice_client
        was_active = bool(vc and (vc.is_playing() or vc.is_paused()))
        title = None if cog.is_radio else cog._queue_previous(vc)
        if title is None:
            await interaction.response.send_message(t("error.no_last_song"), ephemeral=True)
            return
        await interaction.response.send_message(t("status.back_eph", title=title), ephemeral=True)
        if not was_active:
            # Lief etwas, startet after_playing den Song – ein zweiter Start hier
            # (z. B. aus der Pause heraus) würde zwei Songs gleichzeitig anstoßen.
            await _start_if_idle(cog, self.ctx)

    async def _pause(self, interaction: discord.Interaction):
        if self.ctx.voice_client and self.ctx.voice_client.is_playing():
            self.ctx.voice_client.pause()
            self.music_cog._mark_paused()   # Fortschrittsbalken einfrieren
            # is_playing syncen, damit !resume und !p den richtigen Zustand sehen.
            # Keine Meldung: Button wird grün „Fortsetzen", der Balken steht.
            self.music_cog.is_playing = False
        else:
            await interaction.response.send_message(t("error.no_active_song"), ephemeral=True)

    async def _resume(self, interaction: discord.Interaction):
        if self.ctx.voice_client and self.ctx.voice_client.is_paused():
            self.ctx.voice_client.resume()
            self.music_cog._mark_resumed()   # Pausendauer einrechnen, Balken läuft ohne Sprung weiter
            self.music_cog.is_playing = True
            # Pause hatte _stopped_by_user gesetzt – ohne Reset blieben Autoplay,
            # Progressive-Resume und Watchdog bis zum Songende unterdrückt.
            self.music_cog._stopped_by_user = False
        elif not self.music_cog.is_playing and self.music_cog.queue and not self.music_cog.is_radio:
            # Queue vorhanden, aber nichts läuft → starten
            self.music_cog.is_playing = True
            await interaction.response.send_message(t("status.playback_started"), ephemeral=True)
            await self.music_cog.play_next(self.ctx)
        elif not self.music_cog.is_playing and not self.music_cog.queue and not self.music_cog.is_radio and self.song:
            # Queue leer, aber dieser Button kennt den Song → vorne einreihen und starten
            url, title = self.song
            self.music_cog.queue.appendleft((url, title))
            self.music_cog.is_playing = True
            await interaction.response.send_message(t("status.playback_started"), ephemeral=True)
            await self.music_cog.play_next(self.ctx)
        elif not self.music_cog.is_playing and self.music_cog.autoplay_enabled and not self.music_cog.is_radio:
            # Queue leer, aber Autoplay ist an → sofort loslegen
            await interaction.response.send_message(t("status.autoplay_starting"), ephemeral=True)
            spawn(self.music_cog.autoplay(self.ctx), "autoplay")
        else:
            await interaction.response.send_message(t("error.no_song_to_resume"), ephemeral=True)

    async def _on_skip(self, interaction: discord.Interaction):
        if self.music_cog.is_radio:
            self.music_cog._stop_radio()
            if self.ctx.voice_client and self.ctx.voice_client.is_playing():
                stop_playback(self.ctx.voice_client)
            await interaction.response.send_message(t("status.radio_stopped"), ephemeral=True)
            if self.music_cog.queue:
                self.music_cog.is_playing = True
                spawn(self.music_cog.play_next(self.ctx), "play_next")
            return
        # stop() löst den after_playing-Callback aus, der den nächsten Track startet.
        if self.ctx.voice_client and self.ctx.voice_client.is_playing():
            self.music_cog._skipped_np_msg = self.music_cog.now_playing_msg   # Karte verschwindet beim Wechsel
            self.music_cog._stop_for_advance(self.ctx.voice_client)
            await interaction.response.defer()   # stumm: die neue Karte ist Rückmeldung genug
        else:
            await interaction.response.send_message(t("error.no_active_song"), ephemeral=True)

    async def _on_autoplay(self, interaction: discord.Interaction):
        """Schaltet Autoplay an oder aus.

        Wenn Autoplay aktiviert wird und gerade nichts läuft (leere Queue, Bot idle),
        wird sofort ein Song gesucht und gestartet – kein manuelles !p nötig.
        Läuft gerade ein Song, wird der nächste Autoplay-Song sofort gesucht und
        vorgeladen, damit er als „Als Nächstes" in der Karte steht.
        """
        if self.music_cog.is_radio:
            await interaction.response.send_message(t("error.autoplay_radio"), ephemeral=True)
            return
        self.music_cog.autoplay_enabled = not self.music_cog.autoplay_enabled
        logger.info(f"[Autoplay] {'Aktiviert' if self.music_cog.autoplay_enabled else 'Deaktiviert'} per Button")
        await self._push_state(interaction)   # stumm: der Button wird rot bzw. grau

        # Sofort loslegen, wenn Autoplay gerade eingeschaltet wurde und die Queue leer ist.
        if self.music_cog.autoplay_enabled and not self.music_cog.is_playing and not self.music_cog.queue:
            spawn(self.music_cog.autoplay(self.ctx), "autoplay")
        else:
            # Mitten im Song eingeschaltet: nächsten Song jetzt suchen statt erst am Songende.
            self.music_cog._kick_autoplay_prefetch(self.ctx)

    async def _on_loop(self, interaction: discord.Interaction):
        """Schaltet den Loop-Modus für den aktuellen Song um: aus ↔ Song."""
        self.music_cog.loop_mode = "song" if self.music_cog.loop_mode != "song" else None
        await self._push_state(interaction)   # stumm: der Button wird grün bzw. grau

    async def _on_fav(self, interaction: discord.Interaction):
        """⭐: Song in die gemeinsame Favoritenliste aufnehmen oder entfernen."""
        url, title = self.song
        self.music_cog._toggle_favorite(url, title)
        await self._push_state(interaction)   # stumm: ☆ wird ⭐ bzw. umgekehrt

    def _listen_cog(self):
        get_cog = getattr(getattr(self.music_cog, "bot", None), "get_cog", None)
        return get_cog("VoiceListen") if get_cog else None

    async def _on_listen(self, interaction: discord.Interaction):
        """🎙️: Sprachsteuerung an/aus, dasselbe wie !listen on|off."""
        async def show():
            self.sync_state()
            # Anders als _push_state auch auf der Karte, die nach dem Queue-Ende
            # stehen bleibt: gerade dann ruft man den nächsten Song per Sprache.
            cog = self.music_cog
            ended = cog._ended_np[0] if cog._ended_np else None
            alive = any(m is not None and m.id == interaction.message.id for m in (cog.now_playing_msg, ended))
            if not interaction.response.is_done():
                if alive:
                    await interaction.response.edit_message(view=self)
                else:
                    await interaction.response.defer()
            elif alive:
                await interaction.message.edit(view=self)

        await self._listen_cog().toggle(interaction, self.listen.style != discord.ButtonStyle.success, show)

    async def _on_clear(self, interaction: discord.Interaction):
        """❌ oben rechts: dasselbe wie !clear."""
        snapshot = self.music_cog._clear_all(self.ctx.voice_client)
        logger.info(f"[Queue] Geleert per ❌-Button von {interaction.user}")
        # Erst antworten (3-s-Frist der Interaktion), dann die Karte zurückbauen.
        if snapshot is None:
            await interaction.response.send_message(t("status.cleared"))
            await self.music_cog._retire_active_card()
            return
        undo = UndoClearView(self.music_cog, self.ctx, snapshot)
        await interaction.response.send_message(t("status.cleared"), view=undo)
        await self.music_cog._retire_active_card()
        try:
            undo.message = await interaction.original_response()
        except Exception:
            pass   # ohne Nachricht bleibt der Button nach dem Timeout einfach tot


async def _start_if_idle(cog, ctx):
    """Wiedergabe anstoßen, wenn Songs in der Queue liegen, aber nichts läuft."""
    vc = ctx.voice_client
    if cog.is_playing or cog.is_radio or not cog.queue:
        return
    if vc and (vc.is_playing() or vc.is_paused()):
        return
    cog.is_playing = True
    await cog.play_next(ctx)


class UndoClearView(View):
    """„Rückgängig" unter der Geleert-Meldung (30 s): stellt Queue, laufenden
    Song und Loop-Modus aus dem Snapshot von _clear_all wieder her."""

    def __init__(self, music_cog, ctx, snapshot):
        super().__init__(timeout=30)
        self.music_cog = music_cog
        self.ctx = ctx
        self.snapshot = snapshot
        self.message = None   # setzt der Aufrufer nach dem Senden

    @discord.ui.button(label=t("button.undo"), style=discord.ButtonStyle.secondary)
    async def undo(self, interaction: discord.Interaction, button: Button):
        if not await check_same_voice_interaction(interaction, self.ctx.voice_client):
            return
        self.stop()
        count = self.music_cog._restore_cleared(self.snapshot)
        logger.info(f"[Queue] Leeren rückgängig gemacht von {interaction.user} ({count} Songs)")
        await interaction.response.edit_message(content=t("status.clear_undone", count=count), view=None)
        await _start_if_idle(self.music_cog, self.ctx)

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.edit(view=None)   # normale Nachricht mit Text → view=None ist ok
            except discord.HTTPException:
                pass


def retired_card(title):
    """Text-only-Layout für eine abgelöste Now-Playing-Karte: `🎶 Titel`, keine Buttons.

    V2-Nachrichten lassen sich nicht auf content zurückbauen (Flag bleibt), und
    leer darf die Nachricht nie werden (400) – also ein einzelnes TextDisplay.
    """
    view = LayoutView(timeout=None)
    view.add_item(TextDisplay(f"🎶 {title or t('misc.unknown_title')}"))
    return view


class SearchAutoplayView(View):
    """Zeigt Alternativen zum automatisch gestarteten ersten Suchergebnis.

    Der erste Treffer läuft sofort – diese Buttons erscheinen daneben falls
    er nicht das Richtige war. Nach 30 Sekunden verschwinden sie einfach.
    """

    def __init__(self, added_entry, alternatives, music_cog, ctx, base_content=None):
        super().__init__(timeout=30)
        self.added_entry = added_entry
        self.music_cog = music_cog
        self.ctx = ctx
        self.message = None
        self.base_content = base_content or t(
            "status.playing", title=clean_title(added_entry.get("title", t("misc.unknown_title"))))

        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        for i, entry in enumerate(alternatives):
            button = Button(label=t("misc.option", letter=letters[i]), style=discord.ButtonStyle.secondary)
            button.callback = self._make_callback(entry)
            self.add_item(button)

    def _make_callback(self, entry):
        async def callback(interaction: discord.Interaction):
            # REQUIRE_SAME_VOICE: die Alternative überspringt den laufenden Song
            # bzw. baut die Queue um – wie Skip/!move nur aus dem Channel des Bots.
            if not await check_same_voice_interaction(interaction, self.ctx.voice_client):
                return
            url = entry.get("webpage_url") or entry.get("url")
            # Bereinigt wie beim Einreihen – sonst griffe der Titelvergleich
            # mit current_track/Queue unten ins Leere.
            title = clean_title(entry.get("title", t("misc.unknown_title")))
            added_title = clean_title(self.added_entry.get("title", ""))

            if self.music_cog.current_track and self.music_cog.current_track[1] == added_title:
                # Song läuft gerade → Alternative vorne einreihen und aktuellen überspringen
                self.music_cog.queue.appendleft((url, title))
                # Startet gleich → Download sofort anstoßen (wie der !p-Erstreffer)
                self.music_cog.dl.prime_first_hit(url, title)
                if self.ctx.voice_client and (
                    self.ctx.voice_client.is_playing() or self.ctx.voice_client.is_paused()
                ):
                    # Über _stop_for_advance, nicht roh: sonst hielte after_playing den
                    # Stopp einer wachsenden Datei für ein vorzeitiges Dateiende und
                    # reihte den alten Song wieder VOR die Alternative.
                    self.music_cog._stop_for_advance(self.ctx.voice_client)
                await interaction.response.edit_message(
                    content=t("status.switching_to", title=title), view=None
                )
            else:
                # Song wartet noch in der Queue → direkt ersetzen
                queue_list = list(self.music_cog.queue)
                replaced = False
                for i, (_, q_title) in enumerate(queue_list):
                    if q_title == added_title:
                        queue_list[i] = (url, title)
                        replaced = True
                        break
                self.music_cog.queue = deque(queue_list)
                if replaced:
                    # Queue umgebaut → Prefetch auf die neue URL umlenken
                    self.music_cog._restart_prefetch()
                if not replaced:
                    # Song wurde bereits aus der Queue gepoppt. Löst play_next ihn
                    # gerade auf, überspringt es ihn und spielt stattdessen die
                    # Alternative (jetzt vorne in der Queue). Nur dann: ohne
                    # laufenden Resolve des Treffers überspränge play_next später
                    # die Alternative selbst.
                    added_url = self.added_entry.get("webpage_url") or self.added_entry.get("url")
                    if added_url and self.music_cog._resolving_url == added_url:
                        self.music_cog._skip_resolving = True
                    self.music_cog.queue.appendleft((url, title))
                    # Startet gleich → Download sofort anstoßen (wie der !p-Erstreffer)
                    self.music_cog.dl.prime_first_hit(url, title)
                    # Falls play() bereits gestartet hat bevor current_track gesetzt wurde
                    if self.ctx.voice_client and (
                        self.ctx.voice_client.is_playing() or self.ctx.voice_client.is_paused()
                    ):
                        self.music_cog._stop_for_advance(self.ctx.voice_client)
                await interaction.response.edit_message(
                    content=t("status.switching_to", title=title), view=None
                )
                if not self.music_cog.is_playing:
                    self.music_cog.is_playing = True
                    await self.music_cog.play_next(self.ctx)
            self.stop()

        return callback

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(content=self.base_content, view=None)
            except discord.HTTPException:
                pass


class StaleControlsFallback(
    discord.ui.DynamicItem[Button],
    template=rf"{_CUSTOM_ID_PREFIX}:(?!{BOOT_ID}:)[0-9a-f]+:[0-9a-f]+:\w+",
):
    """Fängt Klicks auf Now-Playing-Buttons aus früheren Bot-Läufen ab.

    Wird in setup_hook via bot.add_dynamic_items() registriert. discord.py
    dispatcht Dynamic Items zusätzlich zu Live-Views (nicht nur als Fallback!),
    deshalb schließt das Template die BOOT_ID des laufenden Prozesses per
    negative lookahead aus – ein Klick auf eine lebende View kann hier nie
    landen. Kein State-Rekonstruktionsversuch: nur ephemere Erklärung + tote
    Buttons von der alten Nachricht entfernen.
    """

    def __init__(self, custom_id: str):
        super().__init__(Button(label="…", custom_id=custom_id))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item, match):
        return cls(item.custom_id)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(t("error.stale_controls"), ephemeral=True)
        msg = interaction.message
        try:
            if msg.flags.components_v2:
                # V2-Karte: view=None ließe eine leere Nachricht zurück (400).
                await msg.edit(view=retired_card(_stale_card_title(msg.components)))
            else:
                await msg.edit(view=None)   # Embed-Karte aus der Zeit vor V2
        except (discord.HTTPException, AttributeError):
            pass


def _stale_card_title(components):
    """Titel aus der Titelzeile (NP_HEADING_ID) einer alten V2-Karte holen:
    `### 🎵 [Song – Artist](url)` → `[Song – Artist](url)`. None, wenn keine da."""
    stack = list(components)
    while stack:
        comp = stack.pop(0)
        if getattr(comp, "id", None) == NP_HEADING_ID and hasattr(comp, "content"):
            text = comp.content.lstrip("#").strip()
            rest = text.partition(" ")[2]   # Titelzeile ist immer "<Icon> <Titel>"
            return rest.strip() or None
        stack.extend(getattr(comp, "children", []) or [])
    return None
