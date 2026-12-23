"""Favoriten: eine gemeinsame Liste des Servers (⭐ auf der Karte, !fav, !favs).

Der ⭐ sitzt rechts neben der Dauer-Zeile (Nutzerwunsch 28.11.2026, den 🔗-Button
gibt es seitdem nicht mehr). Belegt das kleine Vorschaubild den Platz, steht er
in einer eigenen Reihe über den Steuer-Buttons.
"""

import asyncio
import json
import types

import discord

import cogs.music_favorites as favmod
from cogs.music_favorites import load_favorites
from tests.conftest import FakeCtx, FakeVoiceClient, build_cog
from tests.test_np_card_controls import FakeInteraction
from utils.i18n import t
from views.music_controls import MusicControlView

YT = "https://www.youtube.com/watch?v=abcdefghijk"
YT_THUMB = "https://i.ytimg.com/vi_webp/abcdefghijk/maxresdefault.webp"


def _card(cog, **kwargs):
    defaults = dict(song=(YT, "Song"), heading="### 🎵 Song", details="**Dauer** 3:30",
                    thumbnail=YT_THUMB)
    defaults.update(kwargs)
    return MusicControlView(cog, FakeCtx(FakeVoiceClient()), **defaults)


def _no_disk(monkeypatch):
    """Toggle schreibt im Hintergrund – in Tests nie in das echte data/."""
    async def fake_save(self):
        self.saved = [list(f) for f in self._fav_list()]
    monkeypatch.setattr(favmod.FavoritesMixin, "_save_favorites", fake_save)


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

def _ids(row):
    return [b["custom_id"].rsplit(":", 1)[1] for b in row["components"]]


def test_star_sits_right_of_the_duration_line():
    async def run():
        parts = _card(build_cog()).to_components()[0]["components"]
        assert [p["type"] for p in parts] == [9, 12, 9, 1], "Titel, Galerie, Details+⭐, Steuerreihe"
        assert parts[2]["components"] == [{"type": 10, "content": "**Dauer** 3:30"}], "keine Uploader-Zeile"
        star = parts[2]["accessory"]
        assert star["custom_id"].endswith(":fav")
        assert star["label"] == "☆" and star["style"] == 2 and "emoji" not in star,             "kein Favorit → leerer Stern"
        assert _ids(parts[3]) == ["back", "pause", "skip", "autoplay", "loop"]
        assert "link" not in str(parts), "kein 🔗-Button mehr"
    asyncio.run(run())


def test_up_next_line_keeps_updating_next_to_the_star():
    cog = build_cog()
    view = _card(cog)
    assert view.sync_state(up_next="Nächster") is True
    details = view.to_components()[0]["components"][2]
    assert details["components"][0]["content"].splitlines() == [
        "**Dauer** 3:30", f"**{t('embed.up_next')}** Nächster",
    ]
    assert details["accessory"]["custom_id"].endswith(":fav")


def test_star_gets_own_row_when_small_thumbnail_takes_the_spot():
    async def run():
        sc = "https://soundcloud.com/a/b"
        view = _card(build_cog(), song=(sc, "T"), thumbnail="https://i1.sndcdn.com/x.jpg")
        parts = view.to_components()[0]["components"]
        assert [p["type"] for p in parts] == [9, 9, 1, 1]
        assert parts[1]["accessory"]["type"] == 11, "Vorschaubild bleibt neben den Details"
        assert _ids(parts[2]) == ["fav"] and _ids(parts[3])[0] == "back"
    asyncio.run(run())


def test_real_card_from_build_np_view():
    """Echte Karte: Titel bleibt ein Link, ⭐ neben den Details, kein 🔗."""
    page = "https://www.youtube.com/watch?v=YqJ-XdoZV00"

    async def run():
        mc = build_cog(types.SimpleNamespace())
        mc._up_next_title = lambda: None
        info = {"webpage_url": page, "uploader": "Magic Boleros",
                "thumbnail": "https://i.ytimg.com/vi/YqJ-XdoZV00/hqdefault.jpg"}
        return mc._build_np_view(FakeCtx(FakeVoiceClient()), info, "https://youtu.be/YqJ-XdoZV00",
                                 "Magic Boleros - Bésame Mucho 🔥 | [Official Video]", 699)

    parts = asyncio.run(run()).to_components()[0]["components"]
    assert [p["type"] for p in parts] == [9, 12, 9, 1]
    assert f"(<{page}>)" in parts[0]["components"][0]["content"], "Titel bleibt ein Link"
    assert parts[2]["accessory"]["custom_id"].endswith(":fav")


def test_radio_card_has_no_star():
    async def run():
        view = MusicControlView(build_cog(), FakeCtx(), heading="### 📻 Sender", details="d")
        assert view.fav is None
        parts = view.to_components()[0]["components"]
        assert [p["type"] for p in parts] == [9, 10, 1], "Details als reiner Text, keine Extra-Reihe"
    asyncio.run(run())


# ---------------------------------------------------------------------------
# Klick und Zustand
# ---------------------------------------------------------------------------

def assert_empty_star(button):
    """Kein Favorit: leerer Umriss-Stern ☆ als Beschriftung, grau, kein Emoji."""
    assert button.label == "☆" and button.emoji is None
    assert button.style == discord.ButtonStyle.secondary


def assert_filled_star(button):
    """Favorit: gelber ⭐-Emoji ohne Beschriftung, Button bleibt grau."""
    assert button.label is None and str(button.emoji) == "⭐"
    assert button.style == discord.ButtonStyle.secondary, "kein Grün – der Stern zeigt den Zustand"


def test_star_click_toggles_shared_list_and_turns_green(monkeypatch):
    _no_disk(monkeypatch)

    async def run():
        cog = build_cog()
        view = _card(cog)
        assert_empty_star(view.fav)

        await view.fav.callback(FakeInteraction())
        await asyncio.sleep(0)
        assert cog._fav_list() == [(YT, "Song")]
        assert_filled_star(view.fav)
        assert cog.saved == [[YT, "Song"]]

        await view.fav.callback(FakeInteraction())
        await asyncio.sleep(0)
        assert cog._fav_list() == []
        assert_empty_star(view.fav)
    asyncio.run(run())


def test_card_of_existing_favorite_starts_green():
    async def run():
        cog = build_cog()
        cog._favorites = [(YT, "Song")]
        assert_filled_star(_card(cog).fav)
    asyncio.run(run())


# ---------------------------------------------------------------------------
# Befehle
# ---------------------------------------------------------------------------

def test_fav_command_toggles_current_song(monkeypatch):
    _no_disk(monkeypatch)

    async def run():
        cog = build_cog()
        ctx = FakeCtx()
        await cog.fav.callback(cog, ctx)
        assert ctx.texts == [t("error.no_active_song")]

        cog.current_track = (YT, "Song_mit|Zeichen", 200)
        await cog.fav.callback(cog, ctx)
        await cog.fav.callback(cog, ctx)
        title = discord.utils.escape_markdown("Song_mit|Zeichen")
        assert ctx.texts[1:] == [t("status.fav_added", title=title), t("status.fav_removed", title=title)]
        assert cog._fav_list() == []
    asyncio.run(run())


def test_favs_list_play_and_remove(monkeypatch):
    _no_disk(monkeypatch)

    async def run():
        cog = build_cog()
        ctx = FakeCtx(FakeVoiceClient())
        await cog.favs.callback(cog, ctx)
        assert ctx.texts == [t("status.no_favs")]

        cog._favorites = [("u1", "Eins"), ("u2", "Zwei_*")]
        await cog.favs.callback(cog, ctx)
        embed = ctx.sent[-1][1]["embed"]
        assert embed.description == "`1.` Eins\n`2.` Zwei\\_\\*"

        cog.is_playing = True
        kicked = []
        cog._kick_prefetch = lambda: kicked.append(True)
        await cog.favs.callback(cog, ctx, "play")
        assert list(cog.queue) == [("u1", "Eins"), ("u2", "Zwei_*")]
        assert ctx.texts[-1] == t("status.favs_queued", count=2) and kicked

        await cog.favs.callback(cog, ctx, "remove", 3)
        assert ctx.texts[-1] == t("error.fav_invalid_number", count=2)
        await cog.favs.callback(cog, ctx, "remove", 1)
        assert cog._fav_list() == [("u2", "Zwei_*")]

        await cog.favs.callback(cog, ctx, "quatsch")
        assert ctx.texts[-1] == t("error.fav_usage")
    asyncio.run(run())


def test_favs_play_starts_when_idle(monkeypatch):
    async def run():
        cog = build_cog()
        cog._favorites = [("u1", "Eins")]
        primed, started = [], []
        cog.dl = types.SimpleNamespace(prime_first_hit=lambda u, ti: primed.append(u))

        async def play_next(ctx):
            started.append(ctx)
        cog.play_next = play_next
        ctx = FakeCtx(FakeVoiceClient())
        await cog.favs.callback(cog, ctx, "play")
        assert primed == ["u1"] and started == [ctx] and cog.is_playing
    asyncio.run(run())


# ---------------------------------------------------------------------------
# Datei
# ---------------------------------------------------------------------------

def test_save_and_load_roundtrip(monkeypatch, tmp_path):
    path = tmp_path / "favorites.json"
    monkeypatch.setattr(favmod, "FAVORITES_FILE", path)

    async def run():
        cog = build_cog()
        cog._favorites = [("u1", "Eins 🔥 | [x]")]
        await cog._save_favorites()
    asyncio.run(run())

    assert json.loads(path.read_text(encoding="utf-8")) == [["u1", "Eins 🔥 | [x]"]]
    assert load_favorites(path) == [("u1", "Eins 🔥 | [x]")]


def test_load_tolerates_missing_and_broken_file(tmp_path):
    assert load_favorites(tmp_path / "fehlt.json") == []
    broken = tmp_path / "kaputt.json"
    broken.write_text("{nicht json", encoding="utf-8")
    assert load_favorites(broken) == []
    wrong = tmp_path / "falsch.json"
    wrong.write_text('{"a": 1}', encoding="utf-8")
    assert load_favorites(wrong) == []


def test_star_respects_same_voice_flag(monkeypatch):
    import config
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def run():
        cog = build_cog()
        view = _card(cog)
        view.ctx.voice_client.channel = object()
        interaction = FakeInteraction()        # user.voice ist None → nicht im Channel
        await view.fav.callback(interaction)
        assert interaction.sent == [(t("error.same_voice_required"), {"ephemeral": True})]
        assert cog._fav_list() == []
    asyncio.run(run())
