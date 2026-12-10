"""„Bin online“-Nachricht nach dem Start (ONLINE_CHANNEL_ID).

Wer den Bot per Tastenkürzel oder ``!restart`` startet, sieht das (minimierte)
Konsolenfenster nicht – die Nachricht im Chat sagt, ab wann Befehle ankommen.
Läuft als Hintergrund-Task aus ``on_ready``; ein fehlender Kanal oder fehlende
Rechte dürfen den Start nie aufhalten und enden als Warnung im Log.

Der Text ist bei jedem Start ein zufälliger Spruch aus
``data/online_messages.txt`` (eine Zeile = ein Spruch, Leerzeilen und
``#``-Zeilen zählen nicht). Ohne Datei oder ohne Sprüche: ``status.online``.
"""
import asyncio
import random

import discord

from utils.i18n import t
from utils.logger import logger
from utils.paths import DATA_DIR

MESSAGES_FILE = DATA_DIR / "online_messages.txt"


def online_text(path=None) -> str:
    """Zufälliger Spruch aus der Datei, sonst der Standardtext der Locale."""
    try:
        # utf-8-sig: der Windows-Editor stellt gern ein BOM voran.
        raw = (path or MESSAGES_FILE).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raw = ""
    lines = [line.strip() for line in raw.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    return random.choice(lines) if lines else t("status.online")


async def announce_online(bot, channel_id: int) -> bool:
    """Schickt die Online-Nachricht in den Kanal. True, wenn sie raus ist."""
    channel = bot.get_channel(channel_id)
    try:
        if channel is None:
            # Nicht im Cache (z. B. Thread) – einmal direkt bei Discord nachfragen.
            channel = await bot.fetch_channel(channel_id)
        text = await asyncio.to_thread(online_text)   # Datei-I/O nicht im Event-Loop
        # silent: kommt bei jedem Start – soll niemanden anpingen, der den
        # Kanal auf „alle Nachrichten“ stehen hat.
        await channel.send(text, silent=True)
    except (discord.DiscordException, AttributeError) as e:
        logger.warning(f"[INIT] Online-Nachricht an Kanal {channel_id} (ONLINE_CHANNEL_ID) gescheitert: "
                       f"{type(e).__name__}: {e}")
        return False
    logger.info(f"[INIT] Online-Nachricht gesendet in #{getattr(channel, 'name', channel_id)}.")
    return True
