"""!radio <url> speichert einen neuen Sender erst, wenn sein Stream einige
Sekunden lief (Audit 2026-12-23, B-12). vc.play() ohne Fehler sagt darüber
nichts: ob FFmpeg die URL öffnen kann, zeigt sich erst am ersten Paket.
"""
import asyncio
import json

import discord

import cogs.music_radio as radio
from cogs.music import MusicCommands
from conftest import FakeCtx, build_cog, cleanup_cog
from test_paused_player_discard import PausableVoiceClient
from utils.i18n import t

URL = "http://93.184.216.34/live"     # IP statt Name: kein DNS im Test
SAVE_AFTER = 0.15


class Quelle:
    def __init__(self, *args, **kwargs):
        pass

    def read(self):
        return b"opus"


def szenario(monkeypatch, tmp_path, ablauf):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(discord, "FFmpegOpusAudio", Quelle)
    monkeypatch.setattr(radio, "RADIO_SAVE_AFTER_SECONDS", SAVE_AFTER)
    monkeypatch.setattr(radio, "RADIO_SAVE_POLL_SECONDS", 0.01)

    async def run():
        mc, ctx = build_cog(), FakeCtx(PausableVoiceClient())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe=f"{URL} Mein Sender")
        assert ctx.voice_client.is_playing()
        await ablauf(mc, ctx, ctx.voice_client)
        mc._stop_radio()
        await asyncio.sleep(0.03)     # wartende Speicher-Tasks enden lassen
        cleanup_cog(mc)

    asyncio.run(run())


def gespeichert():
    try:
        return json.loads(radio.RADIO_STATIONS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def test_laufender_stream_wird_nach_einigen_sekunden_gespeichert(monkeypatch, tmp_path):
    async def ablauf(mc, ctx, vc):
        vc.play_calls[0].read()
        await asyncio.sleep(SAVE_AFTER / 3)
        assert gespeichert() == {}, "nicht schon beim Start"
        await asyncio.sleep(SAVE_AFTER * 2)
        assert gespeichert() == {"meinsender": {"name": "Mein Sender", "url": URL}}
        assert t("radio.station_saved", name="Mein Sender", num=1) in ctx.texts

    szenario(monkeypatch, tmp_path, ablauf)


def test_stream_ohne_ton_wird_nicht_gespeichert(monkeypatch, tmp_path):
    """FFmpeg hängt noch am Verbindungsaufbau: der Player läuft, liefert aber nichts."""
    async def ablauf(mc, ctx, vc):
        await asyncio.sleep(SAVE_AFTER * 3)
        assert gespeichert() == {}

    szenario(monkeypatch, tmp_path, ablauf)


def test_sofort_gestorbener_stream_wird_nicht_gespeichert(monkeypatch, tmp_path):
    async def ablauf(mc, ctx, vc):
        async def kein_reconnect(*args):
            pass

        mc._reconnect_radio = kein_reconnect
        vc.play_calls[0].read()
        vc.end_track()
        await asyncio.sleep(SAVE_AFTER * 3)
        assert gespeichert() == {}

    szenario(monkeypatch, tmp_path, ablauf)


def test_vorher_beendetes_radio_speichert_nichts(monkeypatch, tmp_path):
    async def ablauf(mc, ctx, vc):
        vc.play_calls[0].read()
        await MusicCommands.stop.callback(mc, ctx)
        await asyncio.sleep(SAVE_AFTER * 3)
        assert gespeichert() == {}

    szenario(monkeypatch, tmp_path, ablauf)


def test_inzwischen_geaenderte_senderliste_bleibt_erhalten(monkeypatch, tmp_path):
    async def ablauf(mc, ctx, vc):
        vc.play_calls[0].read()
        radio._write_stations({"meinsender": {"name": "Mein Sender", "url": "https://anderer.example"}})
        await asyncio.sleep(SAVE_AFTER * 3)
        assert list(gespeichert()) == ["meinsender", "meinsender2"]

    szenario(monkeypatch, tmp_path, ablauf)
