"""!p, !next und !now prüfen eine URL vor der ersten Abfrage (Audit 2026-12-23, B-06).

URL_VALIDATION=block ließ sich über diese drei Befehle umgehen: yt_dlps
generischer Extraktor ruft jede http(s)-Adresse vom Bot-Rechner aus ab.
"""
import asyncio

import pytest

import config
from cogs.music import MusicCommands
from conftest import FakeCtx, FakeDownloader, FakeVoiceClient, build_cog, cleanup_cog
from utils.i18n import t

INTERN = "http://127.0.0.1:8765/debug"
EXTERN = "http://93.184.216.34/lied.mp3"     # IP statt Name: kein DNS im Test

BEFEHLE = [MusicCommands.p, MusicCommands.next_song, MusicCommands.now_playing]


class Ydl:
    def extract_info(self, query, download=False):
        return {"webpage_url": query, "title": "Lied"}


def ausfuehren(monkeypatch, befehl, url, modus, radio=False):
    monkeypatch.setattr(config, "URL_VALIDATION", modus)

    async def run():
        dl = FakeDownloader()
        dl.url_ydl = dl.playlist_ydl = Ydl()
        mc = build_cog(dl)
        mc.is_radio = radio
        ctx = FakeCtx(FakeVoiceClient())

        async def play_next(_ctx):
            pass

        mc.play_next = play_next
        await befehl.callback(mc, ctx, eingabe=url)
        await asyncio.sleep(0)
        cleanup_cog(mc)
        return mc, ctx, dl

    return asyncio.run(run())


@pytest.mark.parametrize("befehl", BEFEHLE, ids=lambda b: b.name)
@pytest.mark.parametrize("url", [INTERN, INTERN + "?list=x"])
def test_block_lehnt_interne_adressen_vor_der_abfrage_ab(monkeypatch, befehl, url):
    mc, ctx, dl = ausfuehren(monkeypatch, befehl, url, "block", radio=True)
    assert dl.extract_calls == [] and not mc.queue
    assert ctx.texts == [t("error.url_private")]
    assert mc.is_radio, "eine abgelehnte URL beendet auch den laufenden Sender nicht"


@pytest.mark.parametrize("befehl", BEFEHLE, ids=lambda b: b.name)
def test_warn_spielt_weiter_und_weist_darauf_hin(monkeypatch, befehl):
    mc, ctx, _ = ausfuehren(monkeypatch, befehl, INTERN, "warn")
    assert [url for url, _ in mc.queue] == [INTERN]
    assert ctx.texts[0] == t("warn.url_suspicious")


@pytest.mark.parametrize("befehl", BEFEHLE, ids=lambda b: b.name)
def test_oeffentliche_adresse_geht_ohne_hinweis_durch(monkeypatch, befehl):
    mc, ctx, _ = ausfuehren(monkeypatch, befehl, EXTERN, "block")
    assert [url for url, _ in mc.queue] == [EXTERN]
    assert t("warn.url_suspicious") not in ctx.texts
