"""!resume und der Watchdog setzen is_playing vor dem Auflösen.

Ohne das startet ein !p während des Auflösens ein zweites play_next
(_start_or_prefetch sieht is_playing False): der Verlierer lief in „Already
playing audio" und sein Track wurde mit einer Fehlermeldung verworfen.
"""
import asyncio

import discord
import pytest

from cogs.music import MusicCommands
from conftest import FakeCtx, FakeDownloader, FakeVoiceClient, build_cog, cleanup_cog, make_fake_source

URLS = {k: f"https://www.youtube.com/watch?v={k * 11}" for k in "abc"}


class _Downloader(FakeDownloader):
    """Löst jede URL zu sich selbst auf, mit etwas Netz-Latenz."""

    async def resolve_track(self, url, title, force_download=False, min_buffer_seconds=0):
        self.resolve_calls.append(url)
        await asyncio.sleep(0.02)
        info = {"title": title, "webpage_url": url, "thumbnail": None, "uploader": None, "duration": 200}
        return info, "https://cdn.example/stream", title, 200


class _VoiceClient(FakeVoiceClient):
    """Wie discord.py: play() auf einem belegten Client wirft."""

    def play(self, source, after=None):
        if self._playing:
            raise discord.ClientException("Already playing audio.")
        super().play(source, after=after)


def _cog():
    ctx = FakeCtx(_VoiceClient())
    mc = build_cog(_Downloader())
    mc._last_ctx = ctx
    mc.bot.voice_clients = []
    mc.queue.extend([(URLS["a"], "A"), (URLS["b"], "B")])
    return mc, ctx


async def _resume(mc, ctx):
    await MusicCommands.resume.callback(mc, ctx)


async def _watchdog(mc, ctx):
    mc._stuck_ticks = 1
    await mc._voice_watchdog.coro(mc)


@pytest.mark.parametrize("starten", [_resume, _watchdog])
def test_einreihen_waehrend_des_aufloesens_startet_nichts_doppelt(monkeypatch, tmp_path, starten):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(discord, "FFmpegOpusAudio", make_fake_source())

    async def run():
        mc, ctx = _cog()
        start = asyncio.create_task(starten(mc, ctx))
        await asyncio.sleep(0.005)                       # A wird gerade aufgelöst
        mc.queue.append((URLS["c"], "C"))
        await mc._start_or_prefetch(ctx)                 # !p C
        await start

        assert mc.dl.resolve_calls == [URLS["a"]], "nur ein play_next darf laufen"
        assert mc.current_track[0] == URLS["a"]
        assert [url for url, _ in mc.queue] == [URLS["b"], URLS["c"]]
        assert ctx.texts == [], "keine Fehlermeldung"
        cleanup_cog(mc)

    asyncio.run(run())


@pytest.mark.parametrize("starten", [_resume, _watchdog])
def test_blockierter_start_laesst_is_playing_nicht_haengen(starten):
    """Spricht der DM, startet play_next nichts – dann darf auch das Flag nicht
    stehen bleiben, sonst griffe danach weder !p noch der Watchdog."""
    async def run():
        mc, ctx = _cog()
        mc.bot.dm_speaking = True
        await starten(mc, ctx)
        assert mc.is_playing is False
        assert len(mc.queue) == 2

    asyncio.run(run())


def test_gescheiterter_watchdog_start_bleibt_wiederholbar():
    async def run():
        mc, ctx = _cog()

        async def kaputt(_ctx):
            raise RuntimeError("x")

        mc.play_next = kaputt
        await _watchdog(mc, ctx)
        assert mc.is_playing is False

    asyncio.run(run())
