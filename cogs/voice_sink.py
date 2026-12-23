"""Audio-Empfänger für die Sprachsteuerung.

Die einzige Datei im Projekt, die `voice_recv` auf Modulebene importiert –
deshalb wird sie erst beim Einschalten geladen. Fehlt das (experimentelle)
Paket oder bricht es, betrifft das nur diese Datei; der Rest des Bots läuft
unverändert weiter.

Dekodiert wird hier statt im Paket (`wants_opus() -> True`), aus zwei Gründen
(gleiches Vorgehen wie im DM-Bot, `dmbot/voice/recv.py`):

  1. Discord verschlüsselt Sprache Ende-zu-Ende (DAVE). voice_recv löst nur die
     Transportschicht; das Paket darunter ist noch verschlüsselt und muss erst
     durch die `dave_session` der Verbindung.
  2. Dekodiert das Paket selbst, beendet ein einziger OpusError den kompletten
     Empfang. Hier wird ein kaputtes Paket nur übersprungen.
"""
import davey
from discord.ext import voice_recv
from discord.opus import Decoder

from utils.logger import logger

# Endung jedes DAVE-verschlüsselten Pakets. Pakete ohne sie (Discords
# Stille-Pakete am Satzende, unverschlüsselte Verbindung) sind einfaches Opus.
DAVE_MAGIC = b"\xfa\xfa"

# So viele Pakete in Folge unbrauchbar (20 ms pro Paket, also ~2 s Sprache) →
# einmal warnen. Einzelne Ausfälle beim Betreten des Channels sind normal.
WARN_AFTER_FAILURES = 100


class SpeechSink(voice_recv.AudioSink):
    """Entschlüsselt und dekodiert Sprache, reicht PCM pro Sprecher an die Puffer.

    `write()` läuft im Empfangs-Thread des Pakets, nicht im Event-Loop. Hier
    passiert deshalb bewusst nichts außer Filtern, Dekodieren und Anhängen –
    alles Weitere holt sich der Cog aus den Puffern ab. Es darf nie eine
    Exception hinaus: das Paket beendet sonst den Empfang.
    """

    def __init__(self, buffers, *, clock, ignorieren=None):
        super().__init__()
        self._buffers = buffers
        self._clock = clock
        self._ignorieren = ignorieren or (lambda member: False)
        self._abgelehnt = set()
        self._decoders = {}    # user_id -> Decoder (Opus hat Zustand pro Strom)
        self._failures = 0     # unbrauchbare Pakete in Folge
        self._warned = False

    def wants_opus(self) -> bool:
        return True

    def _decode(self, user_id, packet):
        """Opus-Paket → PCM (48 kHz Stereo). Wirft, wenn es nicht lesbar ist."""
        if packet.endswith(DAVE_MAGIC):
            # discord.py-Interna, wie dead_voice_poller() in utils/voice.py
            session = getattr(getattr(self.voice_client, "_connection", None), "dave_session", None)
            if session is None:
                raise RuntimeError("verschlüsseltes Paket, aber keine dave_session")
            if not session.ready:
                raise RuntimeError("dave_session noch nicht bereit")
            packet = session.decrypt(user_id, davey.MediaType.audio, packet)
        decoder = self._decoders.get(user_id)
        if decoder is None:
            decoder = self._decoders[user_id] = Decoder()
        return decoder.decode(packet, fec=False)

    def write(self, user, data):
        # user ist None, solange die SSRC noch nicht aufgelöst ist – das sind
        # ein paar Frames zu Beginn jeder Sitzung.
        if user is None:
            return
        # Andere Bots nie: sonst transkribiert der Musikbot die Sprachausgabe
        # des DM-Bots und könnte sich selbst Befehle geben.
        if getattr(user, "bot", False) or self._ignorieren(user):
            return

        packet = data.opus
        if not packet:   # Lückenfüller des Pakets für ein verlorenes Paket
            return
        try:
            pcm = self._decode(user.id, packet)
        except Exception as e:
            self._failures += 1
            if self._failures >= WARN_AFTER_FAILURES and not self._warned:
                self._warned = True
                logger.warning(f"[STT] Empfangene Sprache nicht lesbar ({self._failures} Pakete in Folge): "
                               f"{type(e).__name__}: {e}")
            return
        self._failures = 0

        if not self._buffers.add(user.id, pcm, self._clock()):
            # Nur einmal pro Sprecher melden, sonst flutet es das Log.
            if user.id not in self._abgelehnt:
                self._abgelehnt.add(user.id)
                logger.info(f"[STT] Zu viele gleichzeitige Sprecher – "
                            f"{user.display_name} wird nicht gepuffert.")

    def cleanup(self):
        self._abgelehnt.clear()
        self._decoders.clear()
