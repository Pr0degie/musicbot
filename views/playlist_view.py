"""!playlist / !pl – Playlist-Menü mit zwei Ebenen in einer Nachricht.

Übersicht: alle Listen (gespeicherte Playlists, Favoriten, letzte Session)
als Auswahlmenü, dazu „Queue speichern" und „YouTube-Import". Nach der Auswahl
zeigt dieselbe Nachricht die Detailansicht: Titelliste zum Blättern und die
Aktionen der Liste.

Die Ansicht hält keine eigene Logik: Wiedergabe-Aktionen laufen als
``!pl …``-Befehl im Namen des Klickenden (wie in views/help_view.py), alles
andere über die ``pl_op_*``-Methoden des Cogs (cogs/music_playlists.py). Nach
jeder Aktion lädt sie ihren Stand neu von der Platte – sie ist ein
Schnappschuss, andere können zwischendurch dieselbe Playlist ändern.
"""

import copy

import discord
from discord.ui import Button, Select, View

from cogs.music_playlists import PlaylistError
from utils.checks import check_admin_interaction
from utils.i18n import t

# Ein Discord-Auswahlmenü fasst höchstens 25 Einträge.
LISTS_PER_PAGE = 25
TRACKS_PER_PAGE = 15
_COLOR = 0x9B59B6


class _InputModal(discord.ui.Modal):
    """Eingabefenster mit ein oder zwei Textfeldern; ruft danach ``handler``."""

    def __init__(self, title: str, fields: list, handler):
        super().__init__(title=title[:45])
        self._handler = handler
        self.inputs = []
        for label, placeholder, required in fields:
            field = discord.ui.TextInput(
                label=label[:45], placeholder=(placeholder[:100] or None), required=required, max_length=200,
            )
            self.add_item(field)
            self.inputs.append(field)

    async def on_submit(self, interaction: discord.Interaction):
        await self._handler(interaction, *[field.value.strip() for field in self.inputs])


class PlaylistView(View):
    def __init__(self, cog, ctx):
        super().__init__(timeout=180)
        self.cog = cog
        self.bot = ctx.bot
        self._ref_message = getattr(ctx, "message", None)   # Vorlage, um Befehle als Klicker auszuführen
        self.ctx = ctx
        self.message = None
        self.infos = []            # Übersicht: PlaylistInfo je Liste
        self.info = None           # geöffnete Liste; None = Übersicht
        self.tracks = []
        self.list_page = 0
        self.page = 0
        self.selected = None       # Index des gewählten Titels in self.tracks
        self.confirm_delete = False

    # ------------------------------------------------------------------
    # Zustand
    # ------------------------------------------------------------------

    async def send(self, name=None):
        """Menü in den Channel schicken; mit ``name`` direkt die Detailansicht."""
        note = None
        self.infos = await self.cog._pl_overview()
        if name:
            try:
                self.info, self.tracks = await self.cog._pl_load(name)
            except PlaylistError as e:
                note = e.text   # Übersicht trotzdem zeigen – dort steht, was es gibt
        self._render()
        self.message = await self.ctx.send(content=note, embed=self.build_embed(), view=self)

    async def _reload(self):
        """Stand nach einer Aktion neu von der Platte ziehen."""
        self.infos = await self.cog._pl_overview()
        if self.info is not None:
            try:
                self.info, self.tracks = await self.cog._pl_load(self.info.key)
            except PlaylistError:
                self.info, self.tracks = None, []   # inzwischen gelöscht → zurück zur Übersicht
        self.selected = None
        self.confirm_delete = False
        self._render()

    def _list_pages(self) -> int:
        return max(1, -(-len(self.infos) // LISTS_PER_PAGE))

    def _track_pages(self) -> int:
        return max(1, -(-len(self.tracks) // TRACKS_PER_PAGE))

    def _page_range(self) -> range:
        start = self.page * TRACKS_PER_PAGE
        return range(start, min(start + TRACKS_PER_PAGE, len(self.tracks)))

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------

    def _button(self, label_key, style, row, callback, disabled=False, label=None):
        button = Button(label=label or t(label_key), style=style, row=row, disabled=disabled)
        button.callback = callback
        self.add_item(button)
        return button

    def _render(self):
        self.clear_items()
        self.list_page = min(self.list_page, self._list_pages() - 1)
        self.page = min(self.page, self._track_pages() - 1)
        if self.info is None:
            self._render_overview()
        else:
            self._render_detail()

    def _render_overview(self):
        style = discord.ButtonStyle
        start = self.list_page * LISTS_PER_PAGE
        shown = self.infos[start:start + LISTS_PER_PAGE]
        if shown:
            select = Select(placeholder=t("select.pl_choose"), row=0, options=[
                discord.SelectOption(label=info.label[:100], value=info.key[:100], description=self._count_text(info))
                for info in shown
            ])
            select.callback = self._on_choose
            self._list_select = select
            self.add_item(select)
        self._button("button.pl_save_queue", style.primary, 1, self._on_save_queue)
        self._button("button.pl_import", style.secondary, 1, self._on_import)
        if self._list_pages() > 1:
            self._button(None, style.secondary, 1, self._on_list_prev, disabled=self.list_page == 0, label="◀")
            self._button(None, style.secondary, 1, self._on_list_next,
                         disabled=self.list_page >= self._list_pages() - 1, label="▶")

    def _render_detail(self):
        style = discord.ButtonStyle
        info, empty = self.info, not self.tracks
        self._button("button.pl_play", style.success, 0, self._on_play, disabled=empty)
        self._button("button.pl_queue", style.primary, 0, self._on_queue, disabled=empty)
        self._button("button.pl_shuffle", style.secondary, 0, self._on_shuffle, disabled=empty)
        if info.editable:
            visible = self._page_range()
            if self.selected is not None and self.selected not in visible:
                self.selected = None   # Auswahl gilt nur auf ihrer Seite
            if visible:
                select = Select(placeholder=t("select.pl_track"), row=1, options=[
                    discord.SelectOption(label=f"{i + 1}. {self.tracks[i][1]}"[:100], value=str(i),
                                         default=i == self.selected)
                    for i in visible
                ])
                select.callback = self._on_pick_track
                self._track_select = select
                self.add_item(select)
            self._button("button.pl_remove_track", style.danger, 2, self._on_remove_track,
                         disabled=self.selected is None)
            self._button("button.pl_add_current", style.secondary, 2, self._on_add_current)
            self._button("button.pl_add_song", style.secondary, 2, self._on_add_song)
        if info.manageable:
            self._button("button.pl_rename", style.secondary, 3, self._on_rename)
            self._button("button.pl_delete_confirm" if self.confirm_delete else "button.pl_delete",
                         style.danger, 3, self._on_delete)
        pages = self._track_pages()
        self._button(None, style.secondary, 4, self._on_prev, disabled=self.page == 0, label="◀")
        self._button(None, style.secondary, 4, self._on_next, disabled=self.page >= pages - 1, label="▶")
        self._button("button.pl_back", style.secondary, 4, self._on_back)

    @staticmethod
    def _count_text(info) -> str:
        return t("misc.tracks_count", count=info.count) if info.count is not None else t("embed.pl_unreadable")

    def build_embed(self) -> discord.Embed:
        esc = discord.utils.escape_markdown
        if self.info is None:
            start = self.list_page * LISTS_PER_PAGE
            lines = [f"▸ **{esc(info.label)}** · {self._count_text(info)}"
                     for info in self.infos[start:start + LISTS_PER_PAGE]]
            embed = discord.Embed(
                title=t("embed.pl_overview_title", count=len(self.infos)),
                description="\n".join(lines) or t("embed.pl_overview_empty"),
                color=_COLOR,
            )
            footer = t("embed.pl_overview_footer")
            if self._list_pages() > 1:
                footer = f"{t('embed.pl_page', page=self.list_page + 1, pages=self._list_pages())} · {footer}"
            embed.set_footer(text=footer)
            return embed
        lines = [f"`{i + 1}.` {esc(self.tracks[i][1])}" for i in self._page_range()]
        embed = discord.Embed(
            title=t("embed.pl_detail_title", name=self.info.label, count=len(self.tracks))[:256],
            description="\n".join(lines) or t("embed.pl_detail_empty"),
            color=_COLOR,
        )
        embed.set_footer(text=t("embed.pl_page", page=self.page + 1, pages=self._track_pages()))
        return embed

    # ------------------------------------------------------------------
    # Helfer für die Callbacks
    # ------------------------------------------------------------------

    async def _show(self, interaction: discord.Interaction):
        """Aktuellen Stand als Antwort auf den Klick anzeigen."""
        await interaction.response.edit_message(content=None, embed=self.build_embed(), view=self)

    async def _refresh_message(self):
        """Nachricht ohne Interaktions-Antwort aktualisieren (nach Eingabefenstern/Befehlen)."""
        if self.message is None:
            return
        try:
            await self.message.edit(content=None, embed=self.build_embed(), view=self)
        except discord.HTTPException:
            pass

    async def _run_command(self, interaction: discord.Interaction, content: str):
        """Führt ``!<content>`` so aus, als hätte der Klickende es getippt –
        samt Checks, Voice-Join und Meldungen der normalen Befehle."""
        if self._ref_message is None:
            return
        fake = copy.copy(self._ref_message)
        fake.author = interaction.user
        fake.content = f"!{content}"
        ctx = await self.bot.get_context(fake)
        if ctx.command is not None:
            await self.bot.invoke(ctx)

    async def _apply(self, interaction: discord.Interaction, op, *, public: bool = False):
        """Führt eine pl_op_* aus, zeigt den neuen Stand und meldet das
        Ergebnis – nur dem Klickenden, außer bei Aktionen, die alle betreffen."""
        try:
            text = await op
        except PlaylistError as e:
            text, public = e.text, False
        await self._reload()
        if interaction.response.is_done():
            await self._refresh_message()
        else:
            await self._show(interaction)
        await interaction.followup.send(text, ephemeral=not public)

    # ------------------------------------------------------------------
    # Übersicht
    # ------------------------------------------------------------------

    async def _on_choose(self, interaction: discord.Interaction):
        key = self._list_select.values[0]
        try:
            self.info, self.tracks = await self.cog._pl_load(key)
        except PlaylistError as e:
            await self._reload()
            await self._show(interaction)
            await interaction.followup.send(e.text, ephemeral=True)
            return
        self.page, self.selected, self.confirm_delete = 0, None, False
        self._render()
        await self._show(interaction)

    async def _on_list_prev(self, interaction: discord.Interaction):
        self.list_page -= 1
        self._render()
        await self._show(interaction)

    async def _on_list_next(self, interaction: discord.Interaction):
        self.list_page += 1
        self._render()
        await self._show(interaction)

    async def _on_save_queue(self, interaction: discord.Interaction):
        async def submit(inter, name):
            await inter.response.defer()
            await self._apply(inter, self.cog.pl_op_save_queue(name))

        await interaction.response.send_modal(_InputModal(
            t("modal.pl_save_title"), [(t("modal.pl_name_label"), t("modal.pl_name_placeholder"), True)], submit))

    async def _on_import(self, interaction: discord.Interaction):
        async def submit(inter, url, name):
            await inter.response.defer()
            await self._run_command(inter, f"pl import {url} {name}".strip())
            await self._reload()
            await self._refresh_message()

        await interaction.response.send_modal(_InputModal(t("modal.pl_import_title"), [
            (t("modal.pl_url_label"), "https://www.youtube.com/playlist?list=…", True),
            (t("modal.pl_name_optional_label"), "", False),
        ], submit))

    # ------------------------------------------------------------------
    # Detail
    # ------------------------------------------------------------------

    async def _play(self, interaction: discord.Interaction, sub: str):
        self.confirm_delete = False
        self._render()
        await self._show(interaction)   # Klick quittieren, dann den Befehl laufen lassen
        await self._run_command(interaction, f"pl {sub} {self.info.key}")

    async def _on_play(self, interaction: discord.Interaction):
        await self._play(interaction, "play")

    async def _on_queue(self, interaction: discord.Interaction):
        await self._play(interaction, "queue")

    async def _on_shuffle(self, interaction: discord.Interaction):
        await self._play(interaction, "shuffle")

    async def _on_pick_track(self, interaction: discord.Interaction):
        self.selected = int(self._track_select.values[0])
        self._render()
        await self._show(interaction)

    async def _on_remove_track(self, interaction: discord.Interaction):
        if self.selected is None or self.selected >= len(self.tracks):
            await self._apply(interaction, self._gone())
            return
        url = self.tracks[self.selected][0]
        await self._apply(interaction, self.cog.pl_op_remove(self.info.key, self.selected + 1, expected_url=url))

    @staticmethod
    async def _gone():
        raise PlaylistError("error.queue_item_gone")

    async def _on_add_current(self, interaction: discord.Interaction):
        cog = self.cog
        if cog.is_radio or not cog.current_track:
            await interaction.response.send_message(t("error.no_active_song"), ephemeral=True)
            return
        url, title, *_ = cog.current_track
        await self._apply(interaction, cog.pl_op_add(self.info.key, url, title))

    async def _on_add_song(self, interaction: discord.Interaction):
        key = self.info.key

        async def submit(inter, query):
            await inter.response.defer()
            await self._run_command(inter, f"pl add {key} {query}")
            await self._reload()
            await self._refresh_message()

        await interaction.response.send_modal(_InputModal(
            t("modal.pl_add_title"), [(t("modal.pl_add_label"), t("modal.pl_add_placeholder"), True)], submit))

    async def _on_rename(self, interaction: discord.Interaction):
        if not await check_admin_interaction(interaction):
            return
        key = self.info.key

        async def submit(inter, new_name):
            await inter.response.defer()
            op = self.cog.pl_op_rename(key, new_name)
            try:
                text = await op
            except PlaylistError as e:
                await self._reload()
                await self._refresh_message()
                await inter.followup.send(e.text, ephemeral=True)
                return
            # Die geöffnete Liste heißt jetzt anders – unter dem neuen Namen weiterzeigen.
            try:
                self.info, self.tracks = await self.cog._pl_load(new_name)
            except PlaylistError:
                self.info, self.tracks = None, []
            await self._reload()
            await self._refresh_message()
            await inter.followup.send(text)

        await interaction.response.send_modal(_InputModal(
            t("modal.pl_rename_title"), [(t("modal.pl_new_name_label"), key, True)], submit))

    async def _on_delete(self, interaction: discord.Interaction):
        if not await check_admin_interaction(interaction):
            return
        if not self.confirm_delete:
            self.confirm_delete = True   # zweiter Klick löscht wirklich
            self._render()
            await self._show(interaction)
            return
        await self._apply(interaction, self.cog.pl_op_delete(self.info.key), public=True)

    async def _on_prev(self, interaction: discord.Interaction):
        self.page -= 1
        self.confirm_delete = False
        self._render()
        await self._show(interaction)

    async def _on_next(self, interaction: discord.Interaction):
        self.page += 1
        self.confirm_delete = False
        self._render()
        await self._show(interaction)

    async def _on_back(self, interaction: discord.Interaction):
        self.info, self.tracks = None, []
        await self._reload()
        await self._show(interaction)

    async def on_timeout(self):
        if self.message is not None:
            # Abgelaufene Bedienelemente entfernen statt „Interaktion fehlgeschlagen".
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass
