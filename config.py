import os

from dotenv import load_dotenv

from utils.nl_parser import WAKE_DEFAULTS

# Lade Umgebungsvariablen
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# Entweder cookiefile (Pfad zu einer exportierten cookies.txt) ODER Browser setzen.
# cookiefile hat Vorrang. Beide leer (Default) → keine Cookie-Auth: ein geratener
# Browser ohne lesbares Profil ließe im Cookie-Modus jede Abfrage scheitern.
YDL_COOKIES_FILE = os.getenv("YDL_COOKIES_FILE", "")
YDL_BROWSER = os.getenv("YDL_BROWSER", "")
LANGUAGE = os.getenv("LANGUAGE", "en")
# Playlist hinter !baba. Leer (Default) = der Befehl sagt nur, dass sie fehlt.
BABA_PLAYLIST_URL = os.getenv("BABA_PLAYLIST_URL", "").strip()

# DM-Bridge: kleiner HTTP-Server, über den DM-Bot (das "Ohr+Hirn") diesem Bot
# fertige Audiodateien zum Abspielen schickt. Localhost (Default) = Pfad-Modus
# (gemeinsame Platte). Für getrennte Maschinen DM_BRIDGE_HOST auf die Tailscale-/
# LAN-IP (oder 0.0.0.0) setzen; dann kommen die WAV-Bytes übers Netz
# (Entscheidung 010 im DM-Bot-Repo).
DM_BRIDGE_HOST = os.getenv("DM_BRIDGE_HOST", "127.0.0.1")
DM_BRIDGE_PORT = int(os.getenv("DM_BRIDGE_PORT", "8765"))
# Shared Secret, nur nötig wenn nicht-localhost gebunden (Byte-Modus). Muss mit dem
# DM_BRIDGE_SECRET des DM-Bots übereinstimmen. Leer + 127.0.0.1 = klassischer Pfad-Modus.
DM_BRIDGE_SECRET = os.getenv("DM_BRIDGE_SECRET", "")


def _parse_int_bounded(value, lo: int, hi: int, default: int) -> int:
    """Ganzzahl innerhalb der Grenzen; sonst Default."""
    v = str(value or "").strip()
    return int(v) if v.isdigit() and lo <= int(v) <= hi else default


# Unterbricht der DM-Bot laufende Musik, geht sie weiter, sobald so viele Sekunden
# lang kein weiteres /speak kam (ADR 0016). Der DM-Bot schickt jeden Satz einzeln:
# zu klein, und die Musik spielt zwischen zwei Sätzen kurz an.
DM_RESUME_SECONDS = _parse_int_bounded(os.getenv("DM_RESUME_SECONDS", ""), 1, 600, 5)


def _parse_log_mode(value) -> str:
    """"quiet" | "debug" – alles andere (auch leer) fällt auf "quiet" zurück."""
    v = (value or "").strip().lower()
    return v if v in ("quiet", "debug") else "quiet"


# Terminal-Modus: quiet (Default) = wesentliche Ereignisse + alle echten
# Probleme, debug = volle Diagnose. bot.log bekommt IMMER die volle Diagnose
# (einzige Ausnahme: "packets were lost", utils/logger._LostPacketsFilter).
# Zur Laufzeit umschaltbar mit !debug on|off (utils/logger.set_console_mode).
# Wichtig (Invariante): hier wird NIE logging.basicConfig() gerufen – das
# Logging konfiguriert allein utils/logger.py.
LOG_MODE = _parse_log_mode(os.getenv("LOG_MODE", "quiet"))


# --- Security-Flags -----------------------------------------------------------
# Defaults erhalten das heutige Verhalten; scharf geschaltet wird bewusst per .env
# nach dem Live-Test.

def _parse_url_validation(value) -> str:
    """"off" | "warn" | "block" – alles andere (auch leer) fällt auf "warn" zurück."""
    v = (value or "").strip().lower()
    return v if v in ("off", "warn", "block") else "warn"


# SSRF-Schutz für !p/!next/!now <url>, !next url||titel, !radio <url>,
# !pl add <name> <url> und !pl import <url> (utils/url_check.py):
# off = kein Check, warn (Default) = spielt wie bisher + Warnung in Log/Channel,
# block = URLs auf nicht öffentliche Adressen (privat, loopback, link-local,
# Carrier-Grade-NAT/Tailscale, …) werden abgelehnt.
URL_VALIDATION = _parse_url_validation(os.getenv("URL_VALIDATION", "warn"))


def _parse_bool(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _parse_role_id(value) -> int:
    """Discord-Rollen-ID als int; leer oder ungültig → 0 (= kein Gating)."""
    v = str(value or "").strip()
    return int(v) if v.isdigit() else 0


# Wiedergabe-steuernde Commands (!s, !stop, !clear, !eq, !seek, !now, !remove,
# !move, !shuffle, !x, !resume, !loop, !replay, !radio <Sender>, !l) und alle Buttons
# der Now-Playing-Karte, der !q-Ansicht und der Suchtreffer erfordern denselben
# Voice-Channel wie der Bot. !j holt den Bot nicht von seinen Zuhörern weg; !p/!next
# bleiben frei, solange sie nur einreihen (nicht, wenn sie ein laufendes Radio ablösen).
# !pl play/shuffle ersetzen die Queue und sind geprüft, !pl queue verhält sich wie !p.
# false (Default) = kein Check. Owner ist immer ausgenommen (utils/checks.py).
REQUIRE_SAME_VOICE = _parse_bool(os.getenv("REQUIRE_SAME_VOICE", "false"))

# Move-Schutz (cogs/music_voice_guard.py): nur der Owner darf den Bot in einen
# anderen Channel verschieben (per Drag oder !j), sonst geht er zurück.
# false (Default) = heutiges Verhalten (ADR 0004).
MOVE_GUARD = _parse_bool(os.getenv("MOVE_GUARD", "false"))

# Wenn gesetzt: !radio delete/rename, !pl rename/delete, !reloadcookies, !format und !listen
# nur für Mitglieder dieser Rolle ODER den Bot-Owner. 0/leer (Default) = kein Gating.
ADMIN_ROLE_ID = _parse_role_id(os.getenv("ADMIN_ROLE_ID", ""))

# Wenn gesetzt (Discord-Kanal-ID): nach jedem Start schreibt der Bot dort einmal
# „bin online“ (utils/online_notice.py). 0/leer (Default) = keine Nachricht.
ONLINE_CHANNEL_ID = _parse_role_id(os.getenv("ONLINE_CHANNEL_ID", ""))

# Nach dem Start in den Voice-Channel gehen, in dem der Bot-Owner gerade sitzt
# (utils/auto_join.py). false (Default) = er wartet auf !j oder !p.
AUTO_JOIN_OWNER = _parse_bool(os.getenv("AUTO_JOIN_OWNER", "false"))

# In diesem Kanal spielt ein nackter YouTube-Link ohne !p (utils/link_play.py).
# Leer (Default) = der Kanal aus ONLINE_CHANNEL_ID, 0 = aus.
LINK_CHANNEL_ID = _parse_role_id(os.getenv("LINK_CHANNEL_ID") or ONLINE_CHANNEL_ID)


def _parse_max_mb(value) -> int:
    """Nicht-negative Ganzzahl in MB; leer oder ungültig → 0 (= Cleanup aus)."""
    v = str(value or "").strip()
    return int(v) if v.isdigit() else 0


# Maximale Größe des data/downloads/-Ordners in MB. 0 (Default) = kein Cleanup,
# heutiges Verhalten. Wenn gesetzt: nach jedem Download werden die ältesten
# Dateien (mtime) gelöscht, bis das Limit eingehalten ist – niemals Dateien
# zu Songs in Queue/current_track oder die gerade abgespielte Datei.
DOWNLOADS_MAX_MB = _parse_max_mb(os.getenv("DOWNLOADS_MAX_MB", "0"))


# --- Sprachsteuerung ("yo bot, spiel mal ...") ------------------------------

def _parse_user_id(value) -> int:
    """Discord-User-ID als int; leer oder ungültig → 0 (= Funktion aus)."""
    v = str(value or "").strip()
    return int(v) if v.isdigit() else 0


def _parse_id_set(value) -> frozenset:
    """Kommagetrennte Discord-User-IDs → frozenset[int]; Müll wird verworfen."""
    teile = (t.strip() for t in str(value or "").split(","))
    return frozenset(int(t) for t in teile if t.isdigit())


def _parse_csv(value, default: tuple) -> tuple:
    """Kommagetrennte Liste → tuple; leer → default."""
    teile = tuple(t.strip() for t in str(value or "").split(",") if t.strip())
    return teile or default


# Master-Flag für beide Eingänge (DM-Bridge und eigenes Zuhören).
# false (Default) = exakt heutiges Verhalten, /command existiert nicht.
VOICE_CONTROL = _parse_bool(os.getenv("VOICE_CONTROL", "false"))

# Nur der eigene Zuhör-Weg (discord-ext-voice-recv + lokales Whisper).
# Entscheidet die Voice-Client-Klasse beim connect() – Änderung braucht einen
# Neustart. false (Default) = der DM-Bot liefert die Sätze über die DM-Bridge.
VOICE_OWN_LISTEN = _parse_bool(os.getenv("VOICE_OWN_LISTEN", "false"))

# Beim Betreten eines Voice-Channels von selbst zuhören, ohne !listen on. Wirkt nur
# mit VOICE_CONTROL. Von Hand ausgeschaltet bleibt es bis zum nächsten Start aus.
VOICE_AUTO_LISTEN = _parse_bool(os.getenv("VOICE_AUTO_LISTEN", "true"))

# Discord-User-ID des DM-Bots (KI-Dungeon-Master). Sitzt er im selben
# Voice-Channel, hört dieser Bot NICHT selbst zu – ein zweites Whisper daneben
# wäre doppelte Arbeit und doppelter VRAM. 0/leer = keine Weiche.
DM_BOT_USER_ID = _parse_user_id(os.getenv("DM_BOT_USER_ID", ""))

# Weckwörter. Müssen mit der Liste des DM-Bots übereinstimmen – driften sie
# auseinander, reagiert der Bot einfach nicht mehr und niemand weiß warum.
VOICE_WAKE_WORDS = _parse_csv(os.getenv("VOICE_WAKE_WORDS", ""), WAKE_DEFAULTS)

# User-IDs, deren Sprachbefehle ignoriert werden. Gilt für beide Eingänge.
VOICE_BLOCKED_USER_IDS = _parse_id_set(os.getenv("VOICE_BLOCKED_USER_IDS", ""))


def _parse_choice(value, erlaubt: set, default: str) -> str:
    """Whitelist-Auswahl; alles Unbekannte → Default."""
    v = str(value or "").strip().lower()
    return v if v in erlaubt else default


# Whisper-Modell für das eigene Zuhören. medium teilt sich den Cache mit dem
# DM-Bot, muss also nicht erneut heruntergeladen werden.
VOICE_STT_MODEL = _parse_choice(os.getenv("VOICE_STT_MODEL", ""),
                                {"tiny", "base", "small", "medium", "large-v3"}, "medium")
VOICE_STT_DEVICE = _parse_choice(os.getenv("VOICE_STT_DEVICE", ""), {"cuda", "cpu"}, "cuda")
VOICE_STT_COMPUTE = _parse_choice(os.getenv("VOICE_STT_COMPUTE", ""),
                                  {"float16", "int8_float16", "int8", "float32"}, "float16")

# CPU-Fallback bewusst aus: wer parallel spielt, will keine stille CPU-Last,
# sondern eine sichtbare Fehlermeldung.
VOICE_STT_ALLOW_CPU = _parse_bool(os.getenv("VOICE_STT_ALLOW_CPU", "false"))

# Segmentierung: nach wie viel Stille eine Äußerung als beendet gilt, und die
# Grenzen, ab denen sie verworfen bzw. zwangsweise geschnitten wird.
VOICE_SILENCE_MS = _parse_int_bounded(os.getenv("VOICE_SILENCE_MS", ""), 200, 5000, 800)
VOICE_MIN_MS = _parse_int_bounded(os.getenv("VOICE_MIN_MS", ""), 200, 5000, 700)
VOICE_MAX_MS = _parse_int_bounded(os.getenv("VOICE_MAX_MS", ""), 2000, 30000, 12000)
