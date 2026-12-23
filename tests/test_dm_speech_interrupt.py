"""/speak der DM-Bridge trifft auf laufende Musik (Audit 2026-12-23, B-01).

Gefahren wird der echte Weg: DMBridge._play_file stoppt den Song, dessen
after-Callback läuft durch _on_track_end und play_next. Fake sind nur
Voice-Client, Downloader und FFmpeg.
"""
import asyncio

import json
import time

import aiohttp
import discord
import pytest

import cogs.dm_bridge as bridge_mod
import config
from cogs.dm_bridge import DMBridge
from cogs.music import MusicCommands
from conftest import FakeCtx, FakeDownloader, FakeVoiceClient, build_cog, cleanup_cog, make_fake_source

URLS = {k: f"https://www.youtube.com/watch?v={k * 11}" for k in "abc"}
WAV = "satz.wav"
QUIET = 0.15     # Ruhezeit in den Tests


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
    monkeypatch.setattr(config, "DM_RESUME_SECONDS", QUIET)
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
    starts = len(ctx.voice_client.play_calls)
    task = asyncio.create_task(bridge._play_file(ctx.voice_client, WAV))
    while len(ctx.voice_client.play_calls) == starts:   # Bridge stoppt die Musik und wartet 0,2 s
        await asyncio.sleep(0.01)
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


# --- Fortsetzen nach der Ruhezeit (ADR 0016) -----------------------------------

def musik(calls):
    """Die FFmpeg-Starte ohne die WAVs der Bridge: ihre before_options."""
    return [kw.get("before_options") or "" for src, kw in calls if src != WAV]


def gehoert(mc, sekunden):
    """So tun, als liefe der aktuelle Song schon so lange."""
    mc.track_start_time = time.monotonic() - sekunden


def szenario(monkeypatch, tmp_path, ablauf):
    async def run():
        mc, bridge, ctx, calls = setup(monkeypatch, tmp_path)
        try:
            await ablauf(mc, bridge, ctx, calls)
        finally:
            mc._cancel_dm_timer()
            cleanup_cog(mc)

    asyncio.run(run())


def test_song_geht_an_der_hoerposition_weiter(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a", "b")
        gehoert(mc, 60)
        await speak(bridge, ctx)
        assert len(musik(calls)) == 1, "nicht sofort, erst nach der Ruhezeit"
        await asyncio.sleep(QUIET * 2)
        assert mc.current_track[0] == URLS["a"] and mc.is_playing
        assert "-ss 59" in musik(calls)[1]
        assert mc.dl.min_buffer_calls[-1] == 59, "eine wachsende Datei muss bis zur Position reichen"
        assert [u for u, _ in mc.queue] == [URLS["b"]]
        assert mc._play_counts[URLS["a"]] == 1, "derselbe Hördurchgang zählt nur einmal"

    szenario(monkeypatch, tmp_path, ablauf)


def test_zwischen_den_saetzen_bleibt_es_still(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        gehoert(mc, 60)
        for _ in range(3):
            await speak(bridge, ctx)
            await asyncio.sleep(QUIET / 2)
            assert len(musik(calls)) == 1
        await asyncio.sleep(QUIET)
        assert len(musik(calls)) == 2 and "-ss 59" in musik(calls)[1]

    szenario(monkeypatch, tmp_path, ablauf)


def test_zweite_unterbrechung_rechnet_die_erste_position_mit(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        gehoert(mc, 60)
        await speak(bridge, ctx)
        await asyncio.sleep(QUIET * 2)
        gehoert(mc, 30)
        await speak(bridge, ctx)
        await asyncio.sleep(QUIET * 2)
        assert "-ss 88" in musik(calls)[2]       # 59 + 30 - 1
        assert mc._play_counts[URLS["a"]] == 1

    szenario(monkeypatch, tmp_path, ablauf)


def test_speak_waehrend_des_wiederaufloesens_behaelt_die_position(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        gehoert(mc, 60)
        await speak(bridge, ctx)
        mc.dl.delay = 0.3
        await asyncio.sleep(QUIET + 0.05)        # A wird gerade wieder aufgelöst
        assert mc._resolving_url == URLS["a"]
        await speak(bridge, ctx)
        assert mc.current_track is None
        await asyncio.sleep(QUIET * 2 + 0.6)
        assert mc.current_track[0] == URLS["a"] and "-ss 59" in musik(calls)[-1]
        assert mc._play_counts[URLS["a"]] == 1

    szenario(monkeypatch, tmp_path, ablauf)


def test_langes_aufloesen_ueber_die_ruhezeit_startet_nur_einmal(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        mc.dl.delay = 0.6
        anlauf = asyncio.create_task(start(mc, ctx, "a"))
        await asyncio.sleep(0.01)
        await speak(bridge, ctx)                 # kurzer Satz: Ruhezeit endet vor dem Auflösen
        await anlauf
        await asyncio.sleep(QUIET * 2)
        assert mc.dl.resolve_calls == [URLS["a"]]
        assert mc.current_track[0] == URLS["a"] and mc.is_playing

    szenario(monkeypatch, tmp_path, ablauf)


def test_pausierter_song_bleibt_pausiert(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a", "b")
        gehoert(mc, 60)
        await MusicCommands.pause.callback(mc, ctx)
        await speak(bridge, ctx)
        await asyncio.sleep(QUIET * 2)
        assert len(musik(calls)) == 1 and not ctx.voice_client.is_playing()
        await MusicCommands.resume.callback(mc, ctx)
        assert mc.current_track[0] == URLS["a"] and "-ss 59" in musik(calls)[1]

    szenario(monkeypatch, tmp_path, ablauf)


@pytest.mark.parametrize("befehl", ["stop", "pause", "clear"])
@pytest.mark.parametrize("wann", ["sprachausgabe", "ruhezeit"])
def test_gewollter_stopp_bleibt_still(monkeypatch, tmp_path, befehl, wann):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a", "b")

        async def stopp():
            await getattr(MusicCommands, befehl).callback(mc, ctx)

        await speak(bridge, ctx, during=stopp if wann == "sprachausgabe" else None)
        if wann == "ruhezeit":
            await stopp()
        await asyncio.sleep(QUIET * 2)
        assert len(musik(calls)) == 1 and mc.is_playing is False
        await start(mc, ctx, "c")                # danach geht es normal weiter
        await asyncio.sleep(QUIET * 2)
        assert ctx.voice_client.is_playing() and mc.is_playing

    szenario(monkeypatch, tmp_path, ablauf)


def test_radio_startet_neu(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        mc._last_ctx = None                      # Radio ohne vorherigen Song
        assert await mc._play_radio_stream(ctx, "https://radio.example/s", "Sender")
        await speak(bridge, ctx)
        assert mc.is_radio is False
        await asyncio.sleep(QUIET * 2)
        assert mc.is_radio and mc.radio_station_name == "Sender"
        assert len(musik(calls)) == 2 and "-ss" not in musik(calls)[1]
        assert mc._radio_reconnect_count == 0, "kein Reconnect, sondern ein geplanter Neustart"

    szenario(monkeypatch, tmp_path, ablauf)


def test_pausiertes_radio_bleibt_still(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await mc._play_radio_stream(ctx, "https://radio.example/s", "Sender")
        await MusicCommands.pause.callback(mc, ctx)
        await speak(bridge, ctx)
        await asyncio.sleep(QUIET * 2)
        assert len(musik(calls)) == 1 and mc.is_radio is False and mc.is_playing is False

    szenario(monkeypatch, tmp_path, ablauf)


def test_song_waehrend_der_sprachausgabe_loest_den_sender_ab(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await mc._play_radio_stream(ctx, "https://radio.example/s", "Sender")
        await speak(bridge, ctx, during=lambda: start(mc, ctx, "a"))
        await asyncio.sleep(QUIET * 2)
        assert mc.is_radio is False and mc.current_track[0] == URLS["a"]

    szenario(monkeypatch, tmp_path, ablauf)


def test_position_gehoert_zum_eintrag_nicht_zur_url(monkeypatch, tmp_path):
    """Entfernt und neu gewünscht → von vorn; dazwischengeschoben → bleibt erhalten."""
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        gehoert(mc, 60)
        await speak(bridge, ctx)
        mc.queue.appendleft((URLS["b"], "B"))    # !next B
        await asyncio.sleep(QUIET * 2)
        assert mc.current_track[0] == URLS["b"] and "-ss" not in musik(calls)[1]
        ctx.voice_client.end_track()
        await asyncio.sleep(0.05)
        assert mc.current_track[0] == URLS["a"] and "-ss 59" in musik(calls)[2]
        await speak(bridge, ctx)
        mc.queue.clear()
        await start(mc, ctx, "a")
        await asyncio.sleep(QUIET * 2)
        assert "-ss" not in musik(calls)[3]

    szenario(monkeypatch, tmp_path, ablauf)


def test_livestream_geht_am_live_punkt_weiter(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        mc.dl._url_cache = {URLS["a"]: {"is_live": True}}
        gehoert(mc, 60)
        await speak(bridge, ctx)
        await asyncio.sleep(QUIET * 2)
        assert mc.current_track[0] == URLS["a"] and "-ss" not in musik(calls)[1]

    szenario(monkeypatch, tmp_path, ablauf)


def test_loop_reiht_den_unterbrochenen_song_nicht_doppelt_ein(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        mc.loop_mode = "song"
        await start(mc, ctx, "a", "b")
        await speak(bridge, ctx)
        assert [u for u, _ in mc.queue] == [URLS["a"], URLS["b"]]

    szenario(monkeypatch, tmp_path, ablauf)


def test_channel_verlassen_waehrend_der_ruhezeit(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        await speak(bridge, ctx)
        ctx.voice_client = None
        await asyncio.sleep(QUIET * 2)
        assert len(musik(calls)) == 1 and mc.is_playing is False and mc._dm_hold is None

    szenario(monkeypatch, tmp_path, ablauf)


def test_voice_reparatur_wird_abgewartet(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await start(mc, ctx, "a")
        await speak(bridge, ctx)
        mc._voice_healing = True
        await asyncio.sleep(QUIET * 2)
        assert len(musik(calls)) == 1
        mc._voice_healing = False
        await asyncio.sleep(0.6)
        assert mc.current_track[0] == URLS["a"] and ctx.voice_client.is_playing()

    szenario(monkeypatch, tmp_path, ablauf)


def test_ohne_unterbrochene_musik_passiert_nichts(monkeypatch, tmp_path):
    async def ablauf(mc, bridge, ctx, calls):
        await speak(bridge, ctx)
        assert mc._dm_quiet_task is None and mc._dm_hold is None
        await start(mc, ctx, "a")                # keine Ruhezeit für neue Wünsche
        assert mc.current_track[0] == URLS["a"]

    szenario(monkeypatch, tmp_path, ablauf)


def test_speak_antwortet_wie_bisher_und_vor_dem_fortsetzen(monkeypatch, tmp_path):
    """ADR 0008: blockiert bis zum Ende der Wiedergabe, dieselbe Antwort – das
    Fortsetzen kommt erst danach."""
    async def ablauf(mc, bridge, ctx, calls):
        monkeypatch.setattr(bridge_mod, "DM_BRIDGE_HOST", "127.0.0.1")
        monkeypatch.setattr(bridge_mod, "DM_BRIDGE_PORT", 0)
        monkeypatch.setattr(bridge_mod, "DM_BRIDGE_SECRET", "")
        wav = tmp_path / "satz.wav"
        wav.write_bytes(b"RIFF")
        await start(mc, ctx, "a")
        await bridge.cog_load()
        try:
            port = bridge._runner.addresses[0][1]
            async with aiohttp.ClientSession() as session:
                request = asyncio.create_task(session.post(
                    f"http://127.0.0.1:{port}/speak", json={"path": str(wav)}))
                while len(ctx.voice_client.play_calls) < 2:
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.05)
                assert not request.done()
                ctx.voice_client.end_track()
                async with await request as resp:
                    assert resp.status == 200
                    assert json.loads(await resp.text()) == {"status": "played", "path": str(wav)}
                assert mc.current_track is None, "die Musik wartet noch"
            await asyncio.sleep(QUIET * 2)
            assert mc.current_track[0] == URLS["a"]
        finally:
            await bridge.cog_unload()

    szenario(monkeypatch, tmp_path, ablauf)
