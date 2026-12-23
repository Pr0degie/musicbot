"""Empfang der Sprachsteuerung: DAVE-Entschlüsselung, Dekodierung, Filter.

Opus läuft echt durch libopus, nur die DAVE-Session ist ein Fake (eine echte
bräuchte Discords Schlüsselaustausch).
"""
import logging
import types

import discord
import pytest

pytest.importorskip("discord.ext.voice_recv")

from cogs.voice_sink import DAVE_MAGIC, WARN_AFTER_FAILURES, SpeechSink  # noqa: E402
from utils.speech_buffer import SpeakerBuffers  # noqa: E402

if not discord.opus.is_loaded() and not discord.opus._load_default():
    pytest.skip("libopus nicht vorhanden", allow_module_level=True)

FRAME_BYTES = discord.opus.Encoder.FRAME_SIZE   # 20 ms, 48 kHz Stereo


class FakeSession:
    """„Verschlüsselt“ heißt hier: Bytes umgedreht plus DAVE-Endung."""
    ready = True

    def decrypt(self, user_id, media_type, packet):
        if user_id == 666:
            raise ValueError("Failed to decrypt: NoDecryptorForUser")
        return packet[:-len(DAVE_MAGIC)][::-1]


def encrypt(opus):
    return opus[::-1] + DAVE_MAGIC


def opus_frame():
    return discord.opus.Encoder().encode(b"\x10\x00" * (FRAME_BYTES // 2), discord.opus.Encoder.SAMPLES_PER_FRAME)


def make_sink(session=None, **kwargs):
    buffers = SpeakerBuffers(silence_ms=200, min_ms=20)
    sink = SpeechSink(buffers, clock=lambda: 0.0, **kwargs)
    sink._voice_client = types.SimpleNamespace(_connection=types.SimpleNamespace(dave_session=session))
    return sink, buffers


def user(uid=1, bot=False):
    return types.SimpleNamespace(id=uid, bot=bot, display_name=f"user{uid}")


def data(opus):
    return types.SimpleNamespace(opus=opus, pcm=None)


def received(buffers):
    return {uid: len(pcm) for uid, pcm in buffers.due(99.0)}


def test_paket_wird_roh_angefordert():
    """Sonst dekodiert voice_recv den Chiffretext selbst und beendet den Empfang."""
    assert make_sink()[0].wants_opus() is True


def test_verschluesseltes_paket_wird_zu_pcm():
    sink, buffers = make_sink(FakeSession())
    sink.write(user(), data(encrypt(opus_frame())))
    assert received(buffers) == {1: FRAME_BYTES}


@pytest.mark.parametrize("session", [None, FakeSession()])
def test_unverschluesseltes_paket_geht_direkt_durch(session):
    sink, buffers = make_sink(session)
    sink.write(user(), data(opus_frame()))
    assert received(buffers) == {1: FRAME_BYTES}


def test_unlesbare_pakete_werden_uebersprungen_und_einmal_gemeldet(caplog):
    sink, buffers = make_sink(FakeSession())
    with caplog.at_level(logging.WARNING):
        for _ in range(WARN_AFTER_FAILURES * 2):
            sink.write(user(666), data(encrypt(opus_frame())))
    assert len([r for r in caplog.records if "nicht lesbar" in r.getMessage()]) == 1
    # Der Empfang lebt weiter: der nächste Sprecher kommt an.
    sink.write(user(), data(encrypt(opus_frame())))
    assert received(buffers) == {1: FRAME_BYTES}


@pytest.mark.parametrize("session", [None, types.SimpleNamespace(ready=False)])
def test_ohne_bereite_session_kein_chiffretext_im_puffer(session):
    sink, buffers = make_sink(session)
    sink.write(user(), data(encrypt(opus_frame())))
    assert received(buffers) == {}


def test_bots_unbekannte_sprecher_und_luecken_werden_verworfen():
    sink, buffers = make_sink(FakeSession(), ignorieren=lambda m: m.id == 5)
    frame = encrypt(opus_frame())
    sink.write(None, data(frame))
    sink.write(user(2, bot=True), data(frame))
    sink.write(user(5), data(frame))
    sink.write(user(), data(b""))
    assert received(buffers) == {}
