"""!baba spielt die Playlist aus BABA_PLAYLIST_URL – die Adresse steht nicht im
Code (Audit 2026-12-23, B-16)."""
import asyncio

import config
from cogs.music import MusicCommands
from conftest import FakeCtx, build_cog
from utils.i18n import t


class Ctx(FakeCtx):
    def __init__(self):
        super().__init__()
        self.invoked = []

    async def invoke(self, command, **kwargs):
        self.invoked.append((command.name, kwargs))


def baba(monkeypatch, url):
    monkeypatch.setattr(config, "BABA_PLAYLIST_URL", url, raising=False)
    ctx = Ctx()
    asyncio.run(MusicCommands.baba.callback(build_cog(), ctx))
    return ctx


def test_ohne_eintrag_kommt_ein_hinweis(monkeypatch):
    ctx = baba(monkeypatch, "")
    assert ctx.invoked == [] and ctx.texts == [t("error.baba_unset")]


def test_mit_eintrag_laeuft_die_playlist_ueber_p(monkeypatch):
    url = "https://www.youtube.com/playlist?list=BEISPIEL"
    ctx = baba(monkeypatch, url)
    assert ctx.invoked == [("p", {"eingabe": url})] and ctx.texts == []
