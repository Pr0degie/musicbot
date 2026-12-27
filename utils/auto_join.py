"""Nach dem Start in den Voice-Channel des Owners gehen (AUTO_JOIN_OWNER).

Läuft wie die Online-Nachricht als Hintergrund-Task aus dem ersten ``on_ready``:
kein freier Platz, fehlende Rechte oder ein Timeout dürfen den Start nie
aufhalten und enden als Warnung im Log. Sitzt der Owner beim Start in keinem
Channel, passiert nichts – nachgeholt wird der Beitritt nicht.
"""
from utils.logger import logger
from utils.voice import connect_voice


async def owner_voice_channel(bot):
    """Der Voice-Channel, in dem der Bot-Owner gerade sitzt, sonst None."""
    for guild in bot.guilds:
        for channel in guild.voice_channels:
            for member in channel.members:
                if not member.bot and await bot.is_owner(member):
                    return channel
    return None


async def join_owner(bot) -> bool:
    """Verbindet den Bot mit dem Channel des Owners. True, wenn er drin ist."""
    try:
        channel = await owner_voice_channel(bot)
        if channel is None:
            logger.info("[Auto-Join] Owner sitzt in keinem Voice-Channel – bleibe draußen.")
            return False
        if channel.guild.voice_client is not None:
            return False   # ein !j/!p war schneller
        await connect_voice(channel)
    except Exception as e:
        logger.warning(f"[Auto-Join] Beitritt nach dem Start gescheitert: {type(e).__name__}: {e}")
        return False
    logger.info(f"[Auto-Join] Nach dem Start beim Owner in {channel.name}.")
    return True
