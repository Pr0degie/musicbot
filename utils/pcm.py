"""Audio-Umrechnung zwischen Discord und Whisper. Zustandslos.

Discord liefert 48 kHz, 16 bit, stereo, little-endian. Whisper will 16 kHz
mono float32. Kein `audioop` (in Python 3.13 entfernt), kein scipy, kein
FFmpeg-Subprozess – nur numpy, das mit ctranslate2 ohnehin an Bord ist.

numpy wird erst in den Rechenfunktionen importiert: es gehört zu den
optionalen Voice-Paketen (requirements-voice.txt), und die Konstanten hier
brauchen VoiceListen/SpeechBuffers auch ohne eigenes Zuhören beim Start.
"""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

SAMPLE_RATE = 48000
KANAELE = 2
BYTES_PRO_SAMPLE = 2
BYTES_PRO_FRAME = KANAELE * BYTES_PRO_SAMPLE

# 48000 / 16000 = exakt 3 – nach dem Tiefpass genügt jedes dritte Sample.
DEZIMIERUNG = 3
_FILTER_HALB = 48          # Filterlänge je Seite in Samples (1 ms)
_GRENZFREQUENZ = 7400.0    # knapp unter 8 kHz, der Hälfte der Zielrate

_VOLLAUSSCHLAG = 32768.0


def pcm_duration_seconds(nbytes: int) -> float:
    """Wie viele Sekunden Audio stecken in n Bytes Discord-PCM?"""
    return nbytes / float(SAMPLE_RATE * BYTES_PRO_FRAME)


def pcm48_stereo_to_f32_16k(data: bytes) -> "np.ndarray":
    """48 kHz Stereo-PCM → 16 kHz Mono float32, wie Whisper es erwartet.

    Unvollständige Frames am Ende (ein halb angekommenes Paket) werden
    abgeschnitten statt zu werfen. Der Tiefpass davor muss sein: ohne ihn
    spiegeln sich Zischlaute (s, sch, z) in den hörbaren Bereich, und Whisper
    versteht schlechter. Kostet bis ~50 ms, gehört also in einen Thread.
    """
    import numpy as np

    # frombuffer wirft bei ungerader Byte-Zahl – ein halb angekommenes Paket
    # darf die Pipeline aber nicht anhalten.
    roh = np.frombuffer(data[: len(data) - (len(data) % BYTES_PRO_SAMPLE)], dtype="<i2")
    if roh.size == 0:
        return np.zeros(0, dtype=np.float32)

    # Auf ganze Stereo-Frames kürzen, dann Kanäle mitteln.
    roh = roh[: roh.size - (roh.size % KANAELE)]
    mono = roh.reshape(-1, KANAELE).mean(axis=1)

    # Auf ein Vielfaches des Dezimierungsfaktors kürzen, dann mitteln.
    mono = mono[: mono.size - (mono.size % DEZIMIERUNG)]
    if mono.size == 0:
        return np.zeros(0, dtype=np.float32)
    n = np.arange(-_FILTER_HALB, _FILTER_HALB + 1)
    kern = np.sinc(2 * _GRENZFREQUENZ / SAMPLE_RATE * n) * np.hamming(n.size)
    kern /= kern.sum()
    glatt = np.convolve(np.pad(mono, _FILTER_HALB, mode="edge"), kern, mode="valid")
    schmal = glatt[DEZIMIERUNG // 2::DEZIMIERUNG]

    return np.clip(schmal / _VOLLAUSSCHLAG, -1.0, 1.0).astype(np.float32)


def lautester_abschnitt_dbfs(data: bytes, ms: int = 300) -> float:
    """Pegel des lautesten Abschnitts – billiges Rauschgate, bevor die GPU bemüht wird.

    Bewusst nicht der Mittelwert über alles: Pausen ziehen ihn herunter, und
    ein leise gesprochener Satz mit Pausen fiele als Rauschen durch.
    """
    schritt = SAMPLE_RATE * ms // 1000 * BYTES_PRO_FRAME
    return max((rms_dbfs(data[i:i + schritt]) for i in range(0, len(data), schritt)), default=-120.0)


def rms_dbfs(data: bytes) -> float:
    """Mittlerer Pegel in dBFS."""
    import numpy as np

    roh = np.frombuffer(data[: len(data) - (len(data) % BYTES_PRO_SAMPLE)], dtype="<i2")
    if roh.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(np.square(roh.astype(np.float64)))))
    if rms <= 0:
        return -120.0
    return 20.0 * float(np.log10(rms / _VOLLAUSSCHLAG))
