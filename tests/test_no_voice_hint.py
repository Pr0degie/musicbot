"""!loadq, !favs play und !replay, wenn der Bot in keinem Voice-Channel ist
(Audit 2026-12-23, B-15): einreihen wie bisher, nicht beitreten, aber sagen,
warum nichts spielt – statt still herunterzuladen und abzubrechen.
"""
import asyncio
import json

import pytest

import cogs.music_queue_io as qio
from cogs.music import MusicCommands
from conftest import FakeCtx, FakeVoiceClient, build_cog, cleanup_cog
from utils.i18n import t

A = ("https://www.youtube.com/watch?v=aaaaaaaaaaa", "A")


async def loadq(mc, ctx):
    await MusicCommands.loadq.callback(mc, ctx, name="party")


async def favs_play(mc, ctx):
    await MusicCommands.favs.callback(mc, ctx, "play")


async def replay(mc, ctx):
    await MusicCommands.replay.callback(mc, ctx)


@pytest.mark.parametrize("im_voice", [False, True])
@pytest.mark.parametrize("befehl", [loadq, favs_play, replay])
def test_hinweis_statt_stiller_abbruch(monkeypatch, tmp_path, befehl, im_voice):
    monkeypatch.setattr(qio, "PLAYLISTS_DIR", tmp_path)
    (tmp_path / "party.json").write_text(json.dumps([list(A)]), encoding="utf-8")

    async def run():
        mc = build_cog()
        mc._favorites = [A]
        mc.last_played = (*A, 200)
        ctx = FakeCtx(FakeVoiceClient() if im_voice else None)
        starts = []

        async def play_next(_ctx):
            starts.append(_ctx)

        mc.play_next = play_next
        await befehl(mc, ctx)
        assert list(mc.queue) == [A], "eingereiht wird in jedem Fall"
        hinweis = t("status.queued_no_voice")
        if im_voice:
            assert starts == [ctx] and hinweis not in ctx.texts
        else:
            assert starts == [] and mc.dl.primed == []
            assert ctx.texts[-1] == hinweis
            assert mc.is_playing is False, "sonst startete !resume nach !j nichts"
        cleanup_cog(mc)

    asyncio.run(run())
