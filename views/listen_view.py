"""Zuhören-Knopf an der `!listen`-Nachricht (derselbe Schalter wie auf der Karte).

Die custom_id nennt die Aktion ("voicelisten:on"/":off"), nicht bloß „umschalten“:
ein Klick tut damit immer, was der Knopf zeigt, auch wenn inzwischen woanders
umgeschaltet wurde. Feste IDs + timeout=None: VoiceListen.cog_load registriert
die View mit bot.add_view(), alte Nachrichten funktionieren so nach einem
Neustart weiter.
"""
import discord
from discord.ui import Button, View

from utils.i18n import t


class ListenView(View):
    def __init__(self, cog, *, both=False):
        """both: beide Aktionen anlegen – nur für die Registrierung beim Start."""
        super().__init__(timeout=None)
        self.cog = cog
        for on in ((True, False) if both else (not cog.enabled,)):
            button = Button(
                custom_id=f"voicelisten:{'on' if on else 'off'}",
                label=t("button.listen"),
                # Grün = hört zu (der Klick schaltet dann aus), wie Loop auf der Karte
                style=discord.ButtonStyle.secondary if on else discord.ButtonStyle.success,
            )
            button.callback = self._make_callback(on)
            self.add_item(button)

    def _make_callback(self, on):
        async def callback(interaction: discord.Interaction):
            async def show():
                content, view = self.cog.status_text(), ListenView(self.cog)
                if interaction.response.is_done():
                    await interaction.message.edit(content=content, view=view)
                else:
                    await interaction.response.edit_message(content=content, view=view)

            await self.cog.toggle(interaction, on, show)

        return callback
