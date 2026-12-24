import logging
import os
import re
import sys

from config import LOG_MODE
from utils.paths import LOG_DIR

# ---------------------------------------------------------------------------
# Kategorie-Erkennung: Präfix [Foo] am Anfang der Message → eigene Farbe
# ---------------------------------------------------------------------------
_CAT_RE = re.compile(r"^\[([^\]]+)\]")


class _ColorFormatter(logging.Formatter):
    """Farbiger Formatter für den Terminal-Output (StreamHandler).

    Level-Farben:
      DEBUG → grau    INFO → weiß    WARN → gelb    ERROR → rot    CRIT → fett rot

    Kategorie-Farben (erster [Tag] in der Message):
      Nächster Track / Wiedergabe  → bright green
      Prefetch / Cache / Warmup / Resolve / Download → cyan
      Radio                        → bright blue (auf dunkelblauem Grund lesbar)
      Autoplay / Autoplay Prefetch → bright magenta
      Stream                       → yellow
      INIT / SAVE / Queue / …      → dim gray
    """

    _LEVELS = {
        logging.DEBUG:    ("\033[90m",   "DEBUG"),
        logging.INFO:     ("\033[0m",    ""),
        logging.WARNING:  ("\033[33m",   "WARN "),
        logging.ERROR:    ("\033[91m",   "ERROR"),  # helles Rot – pop auf dunkelblauem Grund
        logging.CRITICAL: ("\033[1;91m", "CRIT "),
    }

    _CATS = {
        "Nächster Track":    "\033[92m",
        "Wiedergabe":        "\033[92m",
        "Prefetch":          "\033[36m",
        "Cache":             "\033[36m",
        "Warmup":            "\033[36m",
        "Resolve":           "\033[36m",
        "Download":          "\033[36m",
        "Radio":             "\033[94m",  # helles Blau – Standardblau (34) wäre auf dunkelblauem Grund unlesbar
        "Autoplay":          "\033[95m",  # helles Magenta
        "Autoplay Prefetch": "\033[95m",
        "Stream":            "\033[33m",
        "INIT":              "\033[2m",
        "SAVE":              "\033[2m",
        "Queue":             "\033[2m",
        "play_next":         "\033[2m",
        "Auto-Leave":        "\033[2m",
        "Score":             "\033[2m",
        "Voice":             "\033[2m",  # dim – Reconnect/Watchdog-Hinweise unaufdringlich
        "Voice-Listen":      "\033[2m",
        "Sprachbefehl":      "\033[92m",  # grün wie Wiedergabe – es ist ein Wiedergabe-Auslöser
        "STT":               "\033[36m",
    }

    _GRAY = "\033[90m"
    _RST  = "\033[0m"

    def format(self, record):
        lc, label = self._LEVELS.get(record.levelno, ("\033[0m", "?????"))
        ts  = self.formatTime(record, "%H:%M:%S")
        msg = record.getMessage()

        m = _CAT_RE.match(msg)
        if m:
            cat = m.group(1)
            cc  = self._CATS.get(cat, lc)
            msg = f"{cc}[{cat}]{self._RST}" + msg[len(m.group(0)):]

        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)

        prefix = f"{lc}{label}{self._RST}  " if label else ""
        return f"{self._GRAY}{ts}{self._RST}  {prefix}{msg}"


# ---------------------------------------------------------------------------
# Terminal-Setup: VT/ANSI aktivieren + Fensterhintergrund auf sehr dunkles Blau
# ---------------------------------------------------------------------------

# Sehr dunkles Blau (Navy) als Fensterhintergrund. \033[0m (INFO/Reset im
# Formatter) fällt auf genau diese Default-Farbe zurück → durchgehender Grund.
_BG_COLOR = "#0a0f2c"


def _init_terminal():
    """Aktiviert ANSI-Verarbeitung und schaltet QuickEdit ab (Windows), setzt
    den Hintergrund via OSC 11.

    QuickEdit: ein Klick ins Konsolenfenster startet den Markiermodus
    ("Auswählen …" im Titel) und Windows hält jede Ausgabe an. Die nächste
    Log-Zeile blockiert dann den Event-Loop – der Bot reagiert auf nichts mehr.
    """
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            _ENABLE_VT = 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            for _std in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
                handle = kernel32.GetStdHandle(_std)
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    kernel32.SetConsoleMode(handle, mode.value | _ENABLE_VT)

            _QUICK_EDIT = 0x0040      # ENABLE_QUICK_EDIT_MODE
            _EXTENDED_FLAGS = 0x0080  # ohne dieses Flag ignoriert Windows die Änderung
            handle = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, (mode.value | _EXTENDED_FLAGS) & ~_QUICK_EDIT)
        except Exception:
            pass
    # OSC 11 ; <farbe> BEL → Default-Hintergrund des Terminals setzen.
    # Wird von Terminals ohne OSC-Support stillschweigend ignoriert.
    try:
        sys.stdout.write(f"\033]11;{_BG_COLOR}\007")
        sys.stdout.flush()
    except Exception:
        pass


_init_terminal()

# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------

# Console: farbig, kurzer Timestamp, kein Logger-Name
_console = logging.StreamHandler(sys.stdout)
_console.setFormatter(_ColorFormatter())

# Datei: plain, vollständig – bleibt maschinenlesbar und frei von ANSI-Codes
# MUSICBOT_LOG_FILE: nur für die Testsuite (tests/conftest.py) – sonst landen
# Testsongs, Fake-Channels und simulierte Fehler im echten bot.log und
# verfälschen jede spätere Fehlersuche.
LOG_FILE = os.environ.get("MUSICBOT_LOG_FILE") or str(LOG_DIR / "bot.log")
LOG_KEEP_RUNS = 10
os.makedirs(os.path.dirname(os.path.abspath(LOG_FILE)), exist_ok=True)


def rotate_on_start(path: str, keep: int) -> None:
    """Jeder Bot-Start beginnt ein frisches Log; die letzten `keep` Läufe
    bleiben als <path>.1 (vorheriger Lauf) … <path>.<keep> erhalten.

    Bewusst beim Start statt RotatingFileHandler: unter Windows scheitert das
    Umbenennen, solange irgendein Programm die Datei offen hat – mitten im
    Lauf hieße das bei jeder Zeile "--- Logging error ---". Hier scheitert es
    höchstens einmal (Editor offen, oder !restart: der alte Prozess hält die
    Datei noch), dann wird wie früher einfach angehängt.
    """
    try:
        if os.path.getsize(path) == 0:
            return
    except OSError:
        return   # gibt es noch nicht
    try:
        for i in range(keep - 1, 0, -1):
            if os.path.exists(f"{path}.{i}"):
                os.replace(f"{path}.{i}", f"{path}.{i + 1}")
        os.replace(path, f"{path}.1")
    except OSError:
        pass


rotate_on_start(LOG_FILE, LOG_KEEP_RUNS)
_file = logging.FileHandler(LOG_FILE, encoding="utf-8")
_file.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

# Root-Logger mit beiden Handlern
_root = logging.getLogger()
_root.setLevel(logging.INFO)
_root.addHandler(_console)
_root.addHandler(_file)

# ---------------------------------------------------------------------------
# Terminal-Modi: quiet = wesentliche Ereignisse + alle echten Probleme,
# debug = volle Diagnose.
# Betrifft NUR den Console-Handler – bot.log (_file) bleibt immer vollständig
# (einzige Ausnahme: _LostPacketsFilter unten).
#
# quiet filtert über den [Tag] am Zeilenanfang, nicht über das Handler-Level:
# Songwechsel, Queue-Zustand und Radio laufen als INFO, ein Level-Filter auf
# WARNING würde also den kompletten Normalbetrieb verschlucken.
# ---------------------------------------------------------------------------

# Was im Normalbetrieb sichtbar sein soll: was der Bot gerade tut.
_ESSENTIAL_TAGS = {
    "Nächster Track", "Wiedergabe", "Queue", "Radio", "Autoplay",
    "p", "next", "now",                      # Sucheinstiege ([{log_tag}])
    "Auto-Join", "Auto-Leave", "Auto-Start", "KEINE VERBINDUNG",
    "play_next", "Voice", "DMBridge", "Move-Schutz",
    "INIT", "Cookies", "yt-dlp", "restart", "Maintenance", "Shutdown",
    "Config",                                # fehlende .env-Keys beim Start
    "Sprachbefehl", "Voice-Listen",          # gesprochene Befehle
    "Favoriten",                             # ⭐/!fav – Nutzeraktion
    "Playlist",                              # !pl / Playlist-Menü – Nutzeraktion
}

# Interna der Download-Pipeline: nur in debug interessant. WARNING+ dieser
# Tags erscheint trotzdem, das regelt der Filter unten.
_QUIET_TAGS = {
    "Prefetch", "Autoplay Prefetch", "Progressiv", "Resolve", "Cache",
    "Warmup", "Stream", "SAVE", "Download", "Download-Fallback",
    "SafeUnlink", "Score", "Cleanup",
    "STT",                                   # Transkripte ohne Weckwort
    "Gateway",                               # Discord trennt etwa stündlich routinemäßig
}

_MODES = ("quiet", "debug")
_console_mode = "quiet"


class _ConsoleModeFilter(logging.Filter):
    """quiet: WARNING+ immer (Ausnahme CryptoError), INFO nur bei wesentlichen
    Tags. debug: alles."""

    def filter(self, record):
        if _console_mode == "debug":
            return True
        # Einzelne nicht entschlüsselbare Sprachpakete beim Zuhören: kommen in
        # Schüben, die Musik betrifft es nicht. bot.log behält sie als Spur.
        if (record.name == "discord.ext.voice_recv.reader"
                and str(record.msg).startswith("CryptoError decoding")):
            return False
        if record.levelno >= logging.WARNING:
            return True
        m = _CAT_RE.match(record.getMessage())
        return bool(m) and m.group(1) in _ESSENTIAL_TAGS


_console.addFilter(_ConsoleModeFilter())
_console.setLevel(logging.INFO)


def set_console_mode(mode: str) -> str:
    """Schaltet den Terminal-Modus um ("quiet"|"debug", Unbekanntes → "quiet").
    Gibt den tatsächlich gesetzten Modus zurück."""
    global _console_mode
    _console_mode = mode if mode in _MODES else "quiet"
    return _console_mode


def get_console_mode() -> str:
    return _console_mode


set_console_mode(LOG_MODE)   # Start-Default aus .env

# ---------------------------------------------------------------------------
# Discord-Logging: auf WARNING reduzieren – unterdrückt Gateway/HTTP-Spam.
# Zum Debuggen von Discord-Verbindungsproblemen auskommentieren:
logging.getLogger("discord").setLevel(logging.WARNING)
logging.getLogger("discord.http").setLevel(logging.WARNING)
# Ausnahme Verbindungsaufbau: Resume vs. neue Sitzung, Voice-Close-Codes und
# Voice-Reconnects sind die einzige Spur, wenn nach einem Netz-Abbruch der Ton
# fehlt. Ins Terminal kommen sie im quiet-Modus trotzdem nicht – ohne [Tag]
# filtert der Console-Handler INFO weg, bot.log bekommt alles.
for _name in ("discord.gateway", "discord.client", "discord.voice_state"):
    logging.getLogger(_name).setLevel(logging.INFO)
# logging.getLogger("discord").setLevel(logging.DEBUG)
# logging.getLogger("discord.http").setLevel(logging.DEBUG)
# ---------------------------------------------------------------------------

# Voice-Reconnect-Dämpfung: Discord wirft stille Voice-Verbindungen mit Code
# 1006 weg; discord.py reconnectet automatisch, loggt das aber als ERROR samt
# vollem Traceback. Das ist erwartetes Verhalten – wir reduzieren es auf eine
# ruhige INFO-Zeile ohne Traceback, statt jedes Mal einen roten Stacktrace.


class _VoiceReconnectFilter(logging.Filter):
    def filter(self, record):
        msg = record.getMessage()
        if "Reconnecting" in msg or "1006" in msg or "ConnectionClosed" in msg:
            record.exc_info = None
            record.exc_text = None
            if record.levelno >= logging.ERROR:
                record.levelno = logging.INFO
                record.levelname = "INFO"
                record.msg = "[Voice] Verbindung kurz unterbrochen (idle) – reconnecte automatisch."
                record.args = ()
        return True


logging.getLogger("discord.voice_state").addFilter(_VoiceReconnectFilter())


class _LostPacketsFilter(logging.Filter):
    """Verwirft "N packets were lost being flushed in decoder-…" von voice_recv
    komplett (Terminal und bot.log): beim Zuhören Alltag, hilft bei nichts."""

    def filter(self, record):
        return "packets were lost" not in str(record.msg)


logging.getLogger("discord.ext.voice_recv.opus").addFilter(_LostPacketsFilter())
# ---------------------------------------------------------------------------

logger = logging.getLogger("DiscordMusicBot")
