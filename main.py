from utils.paths import migrate_legacy_layout

# Vor allen weiteren Imports: utils.logger rotiert beim Import das Log, die
# Cogs legen beim Import data/downloads und data/playlists an. Zieht einmalig
# um, was aus der Zeit vor data/ und logs/ noch im Arbeitsverzeichnis liegt.
_migrated, _left_behind = migrate_legacy_layout()

import discord
from cogs.basic import BasicCommands
from cogs.music import MusicCommands
from cogs.dm_bridge import DMBridge
from cogs.voice_listen import VoiceListen
from config import AUTO_JOIN_OWNER, LINK_CHANNEL_ID, ONLINE_CHANNEL_ID, TOKEN
from discord.ext import commands
from utils.link_play import bare_youtube_link
from utils.logger import logger
from utils.shutdown import install_sigint_handler
from utils.tasks import spawn


class MusicBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        # message_content ist Pflicht für Prefix-Commands (!p, !q, etc.) –
        # ohne diesen Intent sieht der Bot den Nachrichteninhalt nicht.
        intents.message_content = True
        # help_command=None deaktiviert den eingebauten !help –
        # wir haben unseren eigenen mit deutschem Text in basic.py.
        # allowed_mentions=none(): der Bot gibt Fremd-Content wieder (YouTube-Titel,
        # !echo, Lyrics) – ein "@everyone" darin darf nie tatsächlich pingen.
        # enable_debug_events: liefert on_socket_raw_receive – daran misst der
        # Music-Cog, wie lange das Gateway vor einem Reconnect still war
        # (Voice-Reparatur nach Abbruch, cogs/music_voice_ui.py).
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
            enable_debug_events=True,
        )

    async def setup_hook(self):
        from utils.env_check import missing_env_keys

        missing = missing_env_keys()
        if missing:
            logger.info(f"[Config] {len(missing)} Einstellung(en) nicht in .env – laufen auf Default: "
                        f"{', '.join(missing)} (Vorlage: .env.example)")
        # Cogs werden hier registriert – BasicCommands für Voice-Management,
        # MusicCommands für alles rund um Wiedergabe und Queue,
        # DMBridge für die HTTP-Bridge zum KI-Dungeon-Master (DM-Bot).
        await self.add_cog(BasicCommands(self))
        await self.add_cog(MusicCommands(self))
        await self.add_cog(DMBridge(self))
        # Gesprochene Befehle ("yo bot, spiel mal ..."). Standardmäßig aus;
        # der Cog tut ohne VOICE_CONTROL und ohne !listen on nichts.
        await self.add_cog(VoiceListen(self))
        # Beantwortet Klicks auf Now-Playing-Buttons aus früheren Bot-Läufen
        # mit einer ephemeren Erklärung statt "Interaktion fehlgeschlagen".
        from views.music_controls import StaleControlsFallback

        self.add_dynamic_items(StaleControlsFallback)

    async def on_message(self, message):
        if message.author.bot:
            return
        # Wenn jemand nur "!" schreibt, wird es als "!help" behandelt.
        if message.content.strip() == "!":
            message.content = "!help"
        elif LINK_CHANNEL_ID and message.channel.id == LINK_CHANNEL_ID:
            # Im Bot-Channel reicht der nackte YouTube-Link, ohne !p davor.
            url = bare_youtube_link(message.content)
            if url:
                message.content = f"!p {url}"
        await self.process_commands(message)

    async def on_ready(self):
        print(f"Bot ist online als {self.user}")
        # Einmalig (on_ready feuert bei Reconnects erneut): yt-dlp-Update-Check
        # als Hintergrund-Task – nur ein Log-Hinweis, kein Auto-Update.
        if not getattr(self, "_ytdlp_check_started", False):
            self._ytdlp_check_started = True
            from utils.ytdlp_update import check_ytdlp_update

            spawn(check_ytdlp_update(), "yt-dlp-Update-Check")
            # Ebenfalls nur beim ersten on_ready: „bin online“ im Chat, falls
            # ein Kanal dafür eingetragen ist (Default aus).
            if ONLINE_CHANNEL_ID:
                from utils.online_notice import announce_online

                spawn(announce_online(self, ONLINE_CHANNEL_ID), "Online-Nachricht")
            # Nach einem Reconnect dagegen baut die Voice-Reparatur neu auf.
            if AUTO_JOIN_OWNER:
                from utils.auto_join import join_owner

                spawn(join_owner(self), "Auto-Join")


if _migrated:
    logger.info(f"[INIT] Laufzeitdaten nach data/ und logs/ umgezogen: {', '.join(_migrated)}")
if _left_behind:
    logger.warning(f"[INIT] Liegt noch im alten Layout (Ziel existiert schon oder Datei gesperrt): "
                   f"{', '.join(_left_behind)} – nächster Versuch beim nächsten Start")

bot = MusicBot()
# Strg+C im Terminal: erstes Signal fragt nur nach, das zweite fährt geordnet
# herunter, ein drittes bricht hart ab (utils/shutdown.py).
install_sigint_handler(bot)
# log_handler=None: Logging wird in utils/logger.py konfiguriert –
# verhindert dass discord.py einen eigenen StreamHandler hinzufügt (doppelte Ausgabe).
try:
    bot.run(TOKEN, log_handler=None)
except Exception:
    # Ohne das stünde ein Startfehler (Token fehlt oder ist falsch, Port der
    # DM-Bridge belegt) nur auf stderr – das Bot-Fenster schließt sich sofort,
    # und in bot.log fände sich nichts davon.
    logger.exception("[INIT] Bot mit Fehler beendet – beim Start meist der Token oder ein belegter Bridge-Port.")
    raise
# Schlusspunkt in bot.log: run() kehrt nur zurück, wenn der Bot wirklich unten
# ist. Fehlt diese Zeile nach einem Strg+C, hing das Herunterfahren – steht sie
# da, kommt alles Weitere im Fenster von start.bat (Terminate batch job/pause).
logger.info("[Shutdown] Bot beendet.")
