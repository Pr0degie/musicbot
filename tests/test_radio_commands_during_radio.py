"""!now <n> und !eq bei laufendem Radio.

Beide stoppten den Sender früher über _stop_for_advance, ohne den Radio-Modus
zu beenden: after_radio hielt das für einen Stream-Abbruch und verband den
Sender neu. Der gewählte Song startete nie, !eq reihte zusätzlich die
Stream-URL des Senders als Song in die Queue ein.
"""

import asyncio

import discord

from conftest import FakeCtx, build_cog, cleanup_cog, make_fake_source
from cogs.music import MusicCommands
from test_paused_player_discard import PausableVoiceClient, _write_station_file
from utils.i18n import t

SONG_A = ("https://www.youtube.com/watch?v=aaaaaaaaaaa", "Song A")
SONG_B = ("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Song B")


class RadioVoiceClient(PausableVoiceClient):
    """stop() meldet das Wiedergabe-Ende sofort – wie der Player-Thread,
    dessen after-Callback (after_radio) gleich nach dem Stopp läuft."""

    def stop(self):
        super().stop()
        self.fire_stopped()


async def _radio_cog(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(discord, "FFmpegOpusAudio", make_fake_source())
    _write_station_file()
    vc = RadioVoiceClient()
    ctx = FakeCtx(vc)
    mc = build_cog()
    reconnects, started = [], []

    async def reconnect(*args, **kwargs):
        reconnects.append(args)

    async def play_next(_ctx):
        started.append(list(mc.queue))

    mc._reconnect_radio = reconnect
    mc.play_next = play_next
    await MusicCommands.radio_play.callback(mc, ctx, eingabe="1")
    assert mc.is_radio and vc.is_playing()
    return mc, ctx, vc, reconnects, started


def test_now_position_beendet_das_radio_und_startet_den_song(monkeypatch, tmp_path):
    async def run():
        mc, ctx, vc, reconnects, started = await _radio_cog(monkeypatch, tmp_path)
        mc.queue.extend([SONG_A, SONG_B])

        await MusicCommands.now_playing.callback(mc, ctx, eingabe="2")
        await asyncio.sleep(0.05)

        assert mc.is_radio is False, "der Song übernimmt – Radio-Modus ist beendet"
        assert reconnects == [], "kein Reconnect des abgelösten Senders"
        assert started == [[SONG_B, SONG_A]], "play_next startet mit dem gewählten Song vorn"
        assert mc._suppress_resume is False, "kein One-Shot-Flag, das in den nächsten Track leakt"
        assert t("status.playing", title="Song B") in ctx.texts
        cleanup_cog(mc)

    asyncio.run(run())


def test_now_position_verwirft_einen_pausierten_sender(monkeypatch, tmp_path):
    """Pausierter Sender: kein Stopp über _stop_for_advance (after_radio
    startet keinen Song) – play_next übernimmt und verwirft den Player."""
    async def run():
        mc, ctx, vc, reconnects, started = await _radio_cog(monkeypatch, tmp_path)
        vc.pause()
        mc.queue.extend([SONG_A, SONG_B])

        await MusicCommands.now_playing.callback(mc, ctx, eingabe="2")

        assert mc.is_radio is False
        assert started == [[SONG_B, SONG_A]]
        assert mc._suppress_resume is False
        assert vc.stop_calls == 0, "den pausierten Player verwirft erst play_next"
        cleanup_cog(mc)

    asyncio.run(run())


def test_eq_bei_radio_setzt_nur_das_preset(monkeypatch, tmp_path):
    async def run():
        mc, ctx, vc, reconnects, started = await _radio_cog(monkeypatch, tmp_path)
        track = mc.current_track

        await MusicCommands.eq.callback(mc, ctx, "flat")
        await asyncio.sleep(0.05)

        assert mc.equalizer == "flat"
        assert list(mc.queue) == [], "die Stream-URL des Senders ist kein Song"
        assert mc.current_track == track and mc.is_radio is True
        assert vc.stop_calls == 0 and vc.is_playing(), "der Sender läuft ungestört weiter"
        assert reconnects == []
        assert ctx.texts[-1] == t("status.eq_set", preset="flat"), "kein Neustart-Hinweis"
        cleanup_cog(mc)

    asyncio.run(run())


def test_eq_startet_einen_laufenden_song_weiterhin_neu():
    """Bestehendes Verhalten ohne Radio bleibt: Song vorn einreihen und stoppen."""
    async def run():
        vc = PausableVoiceClient()
        vc.play(object(), after=lambda error: None)
        ctx = FakeCtx(vc)
        mc = build_cog()
        mc.is_playing = True
        mc.current_track = (*SONG_A, 200)

        await MusicCommands.eq.callback(mc, ctx, "flat")

        assert list(mc.queue) == [SONG_A]
        assert mc._restart_url == SONG_A[0] and mc._suppress_resume is True
        assert vc.stop_calls == 1
        assert ctx.texts[-1] == t("status.eq_set", preset="flat") + t("status.eq_restart")
        cleanup_cog(mc)

    asyncio.run(run())
