"""Tests für die Edit-Drossel alter Now-Playing-Karten.

Discord drosselt Edits an Nachrichten, die älter als eine Stunde sind, in
einem eigenen, engeren Bucket. Der 5-s-Takt des `_progress_loop` lief dort bei
jedem Tick in einen 429 (live 28.11.2026: Song vier Stunden pausiert, dann
fortgesetzt). Alte Karten bekommen den Balken deshalb seltener; Zustandswechsel
(Pause/Fortsetzen, Autoplay, Loop, „Als Nächstes") gehen weiter sofort durch.
"""

import asyncio
import datetime
import time

from cogs import music_voice_ui
from conftest import FakeCtx, FakeMessage, FakeVoiceClient, build_cog


class FakeView:
    def __init__(self):
        self.bodies = []
        self.state_changed = False

    def sync_state(self, up_next=None):
        changed, self.state_changed = self.state_changed, False
        return changed

    def set_body(self, text):
        self.bodies.append(text)


def playing_cog(card_age_s):
    """Cog mit laufendem 10-Minuten-Song und einer Karte des angegebenen Alters."""
    mc = build_cog()
    vc = FakeVoiceClient()
    vc._playing = True
    mc._last_ctx = FakeCtx(vc)
    mc.is_playing = True
    mc.current_track = ("https://example.invalid/a", "Song", 600)
    mc.track_start_time = time.monotonic() - 100
    msg = FakeMessage()
    msg.created_at = (datetime.datetime.now(datetime.timezone.utc)
                      - datetime.timedelta(seconds=card_age_s))
    mc.now_playing_msg = msg
    mc.now_playing_view = FakeView()
    return mc, msg


async def tick(mc, advance_s=5):
    """Ein Loop-Durchlauf, danach läuft der Song `advance_s` Sekunden weiter."""
    await mc._progress_loop.coro(mc)
    mc.track_start_time -= advance_s


def test_fresh_card_is_edited_every_tick():
    async def run():
        mc, msg = playing_cog(card_age_s=60)
        for _ in range(4):
            await tick(mc)
        assert len(msg.edits) == 4

    asyncio.run(run())


def test_old_card_bar_edits_are_throttled():
    async def run():
        mc, msg = playing_cog(card_age_s=4 * 3600)
        for _ in range(4):
            await tick(mc)
        assert len(msg.edits) == 1, "alte Karte: Balken nicht bei jedem Tick editieren (429)"

        # Intervall abgelaufen → der nächste Tick zieht den Balken nach.
        mc._np_last_edit_at -= music_voice_ui.NP_OLD_CARD_EDIT_INTERVAL
        await tick(mc)
        assert len(msg.edits) == 2

    asyncio.run(run())


def test_old_card_state_change_goes_through_immediately():
    async def run():
        mc, msg = playing_cog(card_age_s=4 * 3600)
        await tick(mc)
        assert len(msg.edits) == 1

        mc.now_playing_view.state_changed = True   # z. B. Pause per Befehl
        await tick(mc)
        assert len(msg.edits) == 2, "Zustandswechsel darf die Drossel nicht verzögern"

    asyncio.run(run())


def test_card_without_timestamp_counts_as_fresh():
    """Fakes/Mocks ohne echtes created_at dürfen die Drossel nicht auslösen."""
    assert music_voice_ui.PlaybackUiMixin._np_card_is_old(FakeMessage()) is False
    assert music_voice_ui.PlaybackUiMixin._np_card_is_old(object()) is False
