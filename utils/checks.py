"""Rechte-Checks für Commands – beide Flags sind per Default AUS (heutiges Verhalten).

REQUIRE_SAME_VOICE: Wiedergabe-steuernde Commands und Buttons nur aus dem Voice-Channel des Bots.
ADMIN_ROLE_ID: Verwaltungs-Commands nur für die Admin-Rolle oder den Owner.

Oberste Regel: Der Bot-Owner wird durch keine Flag-Kombination ausgesperrt –
is_owner() gewinnt in beiden Checks immer. Die Fehlermeldung sendet der Check
selbst (i18n); die resultierende CheckFailure schluckt on_command_error still.
"""

import config
from discord.ext import commands
from utils.i18n import t


async def same_voice_allowed(bot, author, vc) -> bool:
    """Kern aller REQUIRE_SAME_VOICE-Prüfungen (ohne Meldung) – Aufruf über
    check_same_voice (Commands) bzw. check_same_voice_interaction (Buttons)."""
    if not getattr(config, "REQUIRE_SAME_VOICE", False):
        return True
    if vc is None or getattr(vc, "channel", None) is None:
        return True
    voice = getattr(author, "voice", None)
    if voice is not None and voice.channel == vc.channel:
        return True
    # Owner-Check zuletzt: kostet ggf. einen API-Call, ist aber die Garantie
    # gegen Selbst-Aussperren.
    return await bot.is_owner(author)


async def check_same_voice(ctx) -> bool:
    """True, wenn der User im selben Voice-Channel sitzt wie der Bot (oder Owner ist).

    Nur aktiv wenn REQUIRE_SAME_VOICE=true. Ist der Bot in keinem Voice-Channel,
    gibt es nichts zu schützen → durchlassen. Direkt aufrufbar für Commands, die
    nur in einem Teil ihrer Zweige die Wiedergabe anfassen (!radio, !j, !l,
    !p/!next bei laufendem Radio) – sendet die Fehlermeldung selbst.
    """
    if not getattr(config, "REQUIRE_SAME_VOICE", False):
        return True   # Flag aus: der ctx wird gar nicht erst angefasst
    if await same_voice_allowed(ctx.bot, ctx.author, ctx.voice_client):
        return True
    await ctx.send(t("error.same_voice_required"))
    return False


async def check_same_voice_interaction(interaction, vc) -> bool:
    """check_same_voice für Buttons und Menüs: geprüft wird, wer geklickt hat.

    Bei einer Absage ist die Interaktion danach beantwortet (ephemer) – der
    Aufrufer steigt nur noch aus.
    """
    if not getattr(config, "REQUIRE_SAME_VOICE", False):
        return True   # Flag aus: die Interaktion wird gar nicht erst angefasst
    if await same_voice_allowed(interaction.client, interaction.user, vc):
        return True
    await interaction.response.send_message(t("error.same_voice_required"), ephemeral=True)
    return False


def require_same_voice():
    """Decorator-Form von check_same_voice für Commands, die immer die Wiedergabe steuern."""
    return commands.check(check_same_voice)


def has_listeners(vc) -> bool:
    """Sitzt außer Bots noch jemand im Voice-Channel des Bots?

    Für !j: einen Bot, dem niemand zuhört, darf jeder zu sich holen – es gibt
    niemanden, dem er weggenommen würde. Lässt sich die Mitgliederliste nicht
    lesen, gilt der Channel als besetzt (im Zweifel schützen).
    """
    members = getattr(getattr(vc, "channel", None), "members", None)
    if members is None:
        return True
    return any(not getattr(m, "bot", False) for m in members)


async def admin_allowed(bot, author) -> bool:
    """Kern der ADMIN_ROLE_ID-Prüfung (ohne Meldung) – Aufruf über check_admin
    (Commands) bzw. check_admin_interaction (Buttons)."""
    role_id = getattr(config, "ADMIN_ROLE_ID", 0)
    if not role_id:
        return True
    roles = getattr(author, "roles", None) or []
    if any(getattr(r, "id", None) == role_id for r in roles):
        return True
    return await bot.is_owner(author)


async def check_admin(ctx) -> bool:
    """True wenn ADMIN_ROLE_ID nicht gesetzt ist, der User die Rolle hat oder Owner ist.

    Direkt aufrufbar (für Subcommands wie !radio delete/rename) – sendet die
    Fehlermeldung selbst.
    """
    if await admin_allowed(ctx.bot, ctx.author):
        return True
    await ctx.send(t("error.admin_required"))
    return False


async def check_admin_interaction(interaction) -> bool:
    """check_admin für Buttons und Menüs: geprüft wird, wer geklickt hat. Bei
    einer Absage ist die Interaktion danach beantwortet (ephemer)."""
    if await admin_allowed(interaction.client, interaction.user):
        return True
    await interaction.response.send_message(t("error.admin_required"), ephemeral=True)
    return False


def require_admin():
    return commands.check(check_admin)
