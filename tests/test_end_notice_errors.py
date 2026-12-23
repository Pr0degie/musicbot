"""Scheitert eine Chat-Meldung am Track- oder Sender-Ende, steht das im Log.

_on_track_end und _on_radio_end laufen auf dem Event-Loop. Ihre Meldungen und
der Radio-Reconnect gingen früher über run_coroutine_threadsafe, deren Future
niemand abholte: ein Fehler darin verschwand still.
"""
import asyncio
import logging
import time

import pytest

import cogs.music_radio as radio_mod
from cogs.music_track_end import TrackRun
from conftest import FakeCtx, build_cog

URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


class _BrokenCtx(FakeCtx):
    async def send(self, *args, **kwargs):
        raise RuntimeError("Missing Permissions")


def _track_end(mc, ctx, elapsed=0.1):
    run = TrackRun(ctx=ctx, url=URL, title="Song", duration=200, filename="https://cdn.example/s",
                   seek_offset=0, is_stream=True, is_growing=False, prog_task=None, stderr_buf=None)
    mc._retry_dead_stream(run, None, elapsed, "input", False)


def _zweiter_stream_versuch_tot(mc, ctx):
    mc._stream_retry_url = URL
    _track_end(mc, ctx)


def _download_fallback_tot(mc, ctx):
    mc._force_download_url = URL
    _track_end(mc, ctx, elapsed=1.5)


def _sender_ende(mc, ctx):
    mc.is_radio = True
    mc._radio_session = token = object()
    mc._on_radio_end(ctx, token, "Eins", None, 1)


def _sender_gibt_auf(mc, ctx):
    mc._radio_reconnect_count = radio_mod.RADIO_MAX_RECONNECTS
    _sender_ende(mc, ctx)


def _reconnect_scheitert(mc, ctx):
    async def kaputt(*args):
        raise RuntimeError("Missing Permissions")

    mc._reconnect_radio = kaputt
    mc._radio_reconnect_count = 0
    _sender_ende(mc, ctx)


@pytest.mark.parametrize("ausloesen", [
    _zweiter_stream_versuch_tot, _download_fallback_tot, _sender_gibt_auf, _reconnect_scheitert,
])
def test_fehler_landet_im_log(caplog, ausloesen):
    async def run():
        mc = build_cog()
        mc.track_start_time = time.monotonic()
        ausloesen(mc, _BrokenCtx())
        await asyncio.sleep(0.01)

    with caplog.at_level(logging.ERROR):
        asyncio.run(run())
    assert "Missing Permissions" in caplog.text
