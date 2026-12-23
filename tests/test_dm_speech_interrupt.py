"""/speak der DM-Bridge trifft auf laufende Musik (Audit 2026-12-23, B-01).

Gefahren wird der echte Weg: DMBridge._play_file stoppt den Song, dessen
after-Callback läuft durch _on_track_end und play_next. Fake sind nur
Voice-Client, Downloader und FFmpeg.
"""
import asyncio

import discord

from cogs.dm_bridge import DMBridge
from conftest import FakeCtx, FakeDownloader, FakeVoiceClient, build_cog, cleanup_cog, make_fake_source

URLS = {k: f"https://www.youtube.com/watch?v={k * 11}" for k in "abc"}
WAV = "satz.wav"


class Voice(FakeVoiceClient):
    """Wie discord.py: stop() löst den after-Callback aus, play() auf einem
    belegten Client wirft, Pause ist ein eigener Zustand."""

    def __init__(self):
        super().__init__()
        self._paused = False
        self.connected = True

    def is_connected(self):
        return self.connected

    def is_paused(self):
        return self._paused

    def pause(self):
        self._playing, self._paused = False, True

    def resume(self):
        self._playing, self._paused = True, False

    def play(self, source, after=None):
        if self._playing:
            raise discord.ClientException("Already playing audio.")
        super().play(source, after=after)

    def stop(self):
        super().stop()
        self._paused = False
        after, self._after = self._after, None
        if after:
            asyncio.get_running_loop().call_soon(after, None)


class Downloader(FakeDownloader):
    """Löst jede URL zu sich selbst auf; `delay` = Dauer des Auflösens."""
    delay = 0

    async def resolve_track(self, url, title, force_download=False, min_buffer_seconds=0):
        self.resolve_calls.append(url)
        self.min_buffer_calls.append(min_buffer_seconds)
        await asyncio.sleep(self.delay)
        info = {"title": title, "webpage_url": url, "thumbnail": None, "uploader": None, "duration": 200}
        return info, "https://cdn.example/stream", title, 200


def setup(monkeypatch, tmp_path):
    """(Music-Cog, Bridge, ctx, FFmpeg-Aufrufe) – muss im Event-Loop laufen."""
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(discord, "FFmpegOpusAudio", make_fake_source(calls))
    ctx = FakeCtx(Voice())
    mc = build_cog(Downloader())
    mc.bot.voice_clients = [ctx.voice_client]
    mc.bot.get_cog = lambda name: mc if name == "MusicCommands" else None
    return mc, DMBridge(mc.bot), ctx, calls


async def start(mc, ctx, *keys):
    mc.queue.extend((URLS[k], k.upper()) for k in keys)
    await mc._start_or_prefetch(ctx)


async def speak(bridge, ctx, during=None):
    """Ein /speak: läuft, bis die WAV zu Ende gespielt ist."""
    task = asyncio.create_task(bridge._play_file(ctx.voice_client, WAV))
    await asyncio.sleep(0.25)          # Bridge stoppt die Musik und wartet 0,2 s
    assert not task.done(), "/speak blockiert bis zum Ende der Wiedergabe"
    if during:
        await during()
    if ctx.voice_client._after:
        ctx.voice_client.end_track()
    await task


def test_nach_der_sprachausgabe_haengt_die_wiedergabe_nicht(monkeypatch, tmp_path):
    """Sicherheitsnetz: der erste Gate-Ausstieg in play_next ließ is_playing
    stehen – danach reihte !p nur noch ein und der Watchdog griff nie."""
    async def run():
        mc, bridge, ctx, _ = setup(monkeypatch, tmp_path)
        await start(mc, ctx, "a", "b")
        assert mc.is_playing

        async def pruefen():
            assert mc.is_playing is False, "nichts spielt, also darf das Flag nicht stehen bleiben"

        await speak(bridge, ctx, during=pruefen)
        cleanup_cog(mc)

    asyncio.run(run())


def test_einreihen_waehrend_der_sprachausgabe_haengt_nicht(monkeypatch, tmp_path):
    async def run():
        mc, bridge, ctx, _ = setup(monkeypatch, tmp_path)

        async def einreihen():
            await start(mc, ctx, "a")
            assert mc.is_playing is False
            assert [url for url, _ in mc.queue] == [URLS["a"]]

        await speak(bridge, ctx, during=einreihen)
        cleanup_cog(mc)

    asyncio.run(run())


def test_radio_gate_laesst_is_playing_stehen():
    """Bei laufendem Radio gehört is_playing dem Sender."""
    async def run():
        mc = build_cog()
        mc.is_radio = mc.is_playing = True
        await mc.play_next(FakeCtx(Voice()))
        assert mc.is_playing is True

    asyncio.run(run())
