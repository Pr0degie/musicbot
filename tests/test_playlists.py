"""Tests für !playlist / !pl (cogs/music_playlists.py) und das Playlist-Menü.

Geprüft wird die Logik, die still Daten kaputt machen kann: Lesen-Ändern-
Schreiben der Playlist-Dateien, Namensauflösung, das Ersetzen der Queue und
die Zustände des Menüs (welche Buttons es wann gibt).
"""

import asyncio
import json
import types

import pytest

import cogs.music_playlists as pl
import cogs.music_queue_io as qio
from cogs.music import MusicCommands
from cogs.music_playlists import FAVS, LAST, PlaylistError
from conftest import FakeCtx, FakeVoiceClient, build_cog
from utils.i18n import t
from views.playlist_view import TRACKS_PER_PAGE, PlaylistView

A = ("https://www.youtube.com/watch?v=aaaaaaaaaaa", "Song A")
B = ("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Song B | [live] *x*")
C = ("https://www.youtube.com/watch?v=ccccccccccc", "Song C")


@pytest.fixture
def store(monkeypatch, tmp_path):
    d = tmp_path / "playlists"
    d.mkdir()
    monkeypatch.setattr(qio, "PLAYLISTS_DIR", d)
    monkeypatch.setattr(qio, "LAST_QUEUE_FILE", tmp_path / "last_queue.json")
    return d


def write(store, name, tracks):
    path = store / f"{name}.json"
    path.write_text(json.dumps([list(track) for track in tracks], ensure_ascii=False), encoding="utf-8")
    return path


def read(store, name):
    return [tuple(entry) for entry in json.loads((store / f"{name}.json").read_text(encoding="utf-8"))]


def make_cog():
    mc = build_cog()
    mc._favorites = []
    mc.fav_saves = []
    mc._schedule_favorites_save = lambda: mc.fav_saves.append(True)   # nie die echte favorites.json anfassen
    mc.started = []

    async def play_next(ctx):
        mc.started.append(list(mc.queue))

    mc.play_next = play_next
    return mc


def make_ctx():
    ctx = FakeCtx(voice_client=FakeVoiceClient())

    async def is_owner(_user):
        return False

    ctx.bot = types.SimpleNamespace(is_owner=is_owner)
    ctx.author = types.SimpleNamespace(voice=None, roles=[])
    return ctx


def fails_with(coro, key):
    with pytest.raises(PlaylistError) as err:
        asyncio.run(coro)
    assert err.value.args[0] == key
    return err.value


# ---------------------------------------------------------------------------
# Speichern, Hinzufügen, Entfernen
# ---------------------------------------------------------------------------

def test_save_queue_writes_current_song_and_queue(store):
    async def run():
        mc = make_cog()
        mc.current_track = (*A, 200)
        mc.queue.append(B)
        text = await mc.pl_op_save_queue("party")
        assert text == t("status.queue_saved", name="party", count=2)

    asyncio.run(run())
    assert read(store, "party") == [A, B]


def test_save_rejects_empty_reserved_and_invalid_names(store):
    mc = make_cog()
    fails_with(mc.pl_op_save_queue("party"), "error.nothing_to_save")
    mc.queue.append(A)
    for name in ("last", "favs", "Play", "delete"):
        fails_with(mc.pl_op_save_queue(name), "error.pl_name_reserved")
    fails_with(mc.pl_op_save_queue("!!!"), "error.invalid_name")
    assert list(store.iterdir()) == []


def test_add_appends_once_and_respects_the_limit(store):
    write(store, "party", [A])
    mc = make_cog()
    assert asyncio.run(mc.pl_op_add("PARTY", *B)) == t(
        "status.pl_track_added", title=r"Song B \| [live] \*x\*", name="party", count=2)
    assert read(store, "party") == [A, B]
    assert asyncio.run(mc.pl_op_add("party", *B)).startswith("ℹ️")   # schon drin
    assert read(store, "party") == [A, B]

    mc.HARD_PLAYLIST_LIMIT = 2
    fails_with(mc.pl_op_add("party", *C), "error.pl_full")
    assert read(store, "party") == [A, B]


def test_remove_follows_the_track_when_the_list_shifted(store):
    write(store, "party", [A, B, C])
    mc = make_cog()
    # Das Menü zeigt B an Position 2 – inzwischen hat jemand A entfernt.
    write(store, "party", [B, C])
    asyncio.run(mc.pl_op_remove("party", 2, expected_url=B[0]))
    assert read(store, "party") == [C]
    fails_with(mc.pl_op_remove("party", 2, expected_url=B[0]), "error.pl_invalid_number")   # schon weg
    fails_with(mc.pl_op_remove("party", 5), "error.pl_invalid_number")
    assert read(store, "party") == [C]


def test_rename_and_delete(store):
    write(store, "party", [A])
    write(store, "chill", [B])
    mc = make_cog()
    fails_with(mc.pl_op_rename("party", "CHILL"), "error.pl_exists")
    fails_with(mc.pl_op_rename("party", "shuffle"), "error.pl_name_reserved")
    fails_with(mc.pl_op_rename("gibtsnicht", "neu"), "error.pl_not_found")
    asyncio.run(mc.pl_op_rename("party", "Party Hart"))
    assert read(store, "Party Hart") == [A] and not (store / "party.json").exists()
    asyncio.run(mc.pl_op_delete("party hart"))
    assert sorted(p.name for p in store.iterdir()) == ["chill.json"]


def test_broken_file_is_reported_not_overwritten(store):
    (store / "kaputt.json").write_text("{nope", encoding="utf-8")
    mc = make_cog()
    fails_with(mc.pl_op_add("kaputt", *A), "error.playlist_invalid")
    assert (store / "kaputt.json").read_text(encoding="utf-8") == "{nope"


def test_favorites_are_editable_last_session_is_not(store):
    qio.LAST_QUEUE_FILE.write_text(json.dumps([list(A)]), encoding="utf-8")
    mc = make_cog()
    mc._favorites = [A]
    asyncio.run(mc.pl_op_add("favs", *B))
    assert mc._favorites == [A, B] and mc.fav_saves == [True]
    asyncio.run(mc.pl_op_remove("Favoriten", 1))
    assert mc._favorites == [B]
    fails_with(mc.pl_op_delete("favs"), "error.pl_readonly")
    fails_with(mc.pl_op_add("last", *B), "error.pl_readonly")
    fails_with(mc.pl_op_rename("last", "neu"), "error.pl_readonly")
    assert list(store.iterdir()) == []


def test_overview_lists_files_then_favorites_and_last_session(store):
    write(store, "party", [A, B])
    (store / "kaputt.json").write_text("{nope", encoding="utf-8")
    write(store, "favs", [C])   # von der Sonderliste verdeckt
    qio.LAST_QUEUE_FILE.write_text(json.dumps([list(A)]), encoding="utf-8")
    mc = make_cog()
    mc._favorites = [A, B, C]
    infos = asyncio.run(mc._pl_overview())
    assert [(i.key, i.kind, i.count) for i in infos] == [
        ("kaputt", "file", None), ("party", "file", 2), (FAVS, "favs", 3), (LAST, "last", 1)]


def test_split_takes_the_longest_existing_name(store):
    write(store, "party", [A])
    write(store, "party hart", [A])
    mc = make_cog()
    split = lambda text: asyncio.run(mc._pl_split(text))   # noqa: E731
    assert split("Party Hart darude sandstorm") == ("Party Hart", "darude sandstorm")
    assert split("party  darude") == ("party", "darude")
    assert split("party hart") == ("party hart", "")
    assert split("neu eins zwei") == ("neu", "eins zwei")
    assert split("  ") == ("", "")


# ---------------------------------------------------------------------------
# Wiedergabe
# ---------------------------------------------------------------------------

def test_play_replaces_the_queue_and_starts(store):
    async def run():
        write(store, "party", [A, B])
        mc, ctx = make_cog(), make_ctx()
        mc.queue.append(C)
        await MusicCommands.pl_play.callback(mc, ctx, name="party")
        assert list(mc.queue) == [A, B] and mc.started == [[A, B]]
        assert ctx.texts == [t("status.pl_playing", name="party", count=2)]

    asyncio.run(run())


def test_play_while_a_song_runs_stops_it_instead_of_starting_twice(store):
    async def run():
        write(store, "party", [A, B])
        mc, ctx = make_cog(), make_ctx()
        mc.is_playing = True
        ctx.voice_client._playing = True
        stopped = []
        mc._stop_for_advance = stopped.append
        await MusicCommands.pl_play.callback(mc, ctx, name="party")
        assert list(mc.queue) == [A, B]
        assert stopped == [ctx.voice_client] and mc.started == []   # after_playing startet den ersten Titel

    asyncio.run(run())


def test_queue_appends_and_keeps_what_was_there(store):
    async def run():
        write(store, "party", [A, B])
        mc, ctx = make_cog(), make_ctx()
        mc.queue.append(C)
        await MusicCommands.pl_queue.callback(mc, ctx, name="party")
        assert list(mc.queue) == [C, A, B] and mc.started == [[C, A, B]]
        assert mc.dl.primed == [C]
        assert ctx.texts == [t("status.queue_loaded", name="party", count=2)]

    asyncio.run(run())


def test_shuffle_plays_every_track_exactly_once(store):
    async def run():
        tracks = [(f"https://example.invalid/{i}", f"Song {i}") for i in range(30)]
        write(store, "party", tracks)
        mc, ctx = make_cog(), make_ctx()
        await MusicCommands.pl_shuffle.callback(mc, ctx, name="party")
        assert sorted(mc.queue) == sorted(tracks) and list(mc.queue) != tracks

    asyncio.run(run())


def test_start_reports_missing_empty_and_oversized_lists(store):
    async def run():
        write(store, "leer", [])
        write(store, "riesig", [A, B, C])
        mc, ctx = make_cog(), make_ctx()
        mc.HARD_PLAYLIST_LIMIT = 2
        mc.queue.append(C)
        for name in ("gibtsnicht", "leer", "riesig", None):
            await MusicCommands.pl_play.callback(mc, ctx, name=name)
        assert ctx.texts == [
            t("error.pl_not_found", name="gibtsnicht"),
            t("error.pl_empty", name="leer"),
            t("error.playlist_too_large", name="riesig", limit=2),
            t("error.pl_usage"),
        ]
        assert list(mc.queue) == [C] and mc.started == []   # nichts ersetzt, nichts gestartet

    asyncio.run(run())


def test_import_saves_the_playlist_without_queueing(store, monkeypatch):
    async def allow(_ctx, _url):
        return True

    async def run():
        monkeypatch.setattr(pl, "enforce_url_policy", allow)
        mc, ctx = make_cog(), make_ctx()
        mc.dl.playlist_ydl = types.SimpleNamespace(extract_info=lambda query, download=False: {
            "title": "Beste Mucke!!", "entries": [
                {"webpage_url": A[0], "title": A[1]}, {"url": B[0], "title": B[1]}, {"title": "ohne URL"}],
        })
        url = "https://www.youtube.com/playlist?list=PLx"
        await MusicCommands.pl_import.callback(mc, ctx, url)
        assert read(store, "Beste Mucke") == [A, B]
        assert list(mc.queue) == [] and mc.started == []
        await MusicCommands.pl_import.callback(mc, ctx, url)   # zweiter Import überschreibt nicht still
        assert ctx.texts[-1] == t("error.pl_exists", name="Beste Mucke")

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Menü
# ---------------------------------------------------------------------------

class FakeInteraction:
    def __init__(self):
        self.edited, self.followups, self.sent, self.modals = [], [], [], []
        self.user = types.SimpleNamespace(voice=None, roles=[])
        self._done = False
        self.response = types.SimpleNamespace(
            edit_message=self._edit, send_message=self._send, send_modal=self._modal,
            defer=self._defer, is_done=lambda: self._done)
        self.followup = types.SimpleNamespace(send=self._followup)

        async def _is_owner(_user):
            return False

        self.client = types.SimpleNamespace(is_owner=_is_owner)

    async def _edit(self, **kwargs):
        self._done = True
        self.edited.append(kwargs)

    async def _send(self, content=None, **kwargs):
        self._done = True
        self.sent.append((content, kwargs))

    async def _modal(self, modal):
        self._done = True
        self.modals.append(modal)

    async def _defer(self):
        self._done = True

    async def _followup(self, content=None, **kwargs):
        self.followups.append((content, kwargs))


def labels(view):
    return [getattr(item, "label", None) or "<select>" for item in view.children]


async def open_view(mc, name=None):
    ctx = make_ctx()
    view = PlaylistView(mc, ctx)
    await view.send(name)
    return view, ctx


async def click(view, label_key, interaction=None):
    interaction = interaction or FakeInteraction()
    button = next(item for item in view.children if getattr(item, "label", None) == t(label_key))
    await button.callback(interaction)
    return interaction


def test_menu_overview_then_detail(store):
    async def run():
        write(store, "party", [A, B])
        mc = make_cog()
        view, ctx = await open_view(mc)
        assert labels(view) == ["<select>", t("button.pl_save_queue"), t("button.pl_import")]
        assert "party" in ctx.sent[0][1]["embed"].description

        view._list_select._values = ["party"]
        inter = FakeInteraction()
        await view._list_select.callback(inter)
        assert labels(view) == [
            t("button.pl_play"), t("button.pl_queue"), t("button.pl_shuffle"), "<select>",
            t("button.pl_remove_track"), t("button.pl_add_current"), t("button.pl_add_song"),
            t("button.pl_rename"), t("button.pl_delete"), "◀", "▶", t("button.pl_back")]
        # Hässliche Echtdaten: Markdown im Titel darf die Liste nicht zerlegen.
        assert r"Song B \| [live] \*x\*" in inter.edited[0]["embed"].description

        await click(view, "button.pl_back")
        assert labels(view)[0] == "<select>" and view.info is None

    asyncio.run(run())


def test_menu_empty_store_and_unknown_name(store):
    async def run():
        mc = make_cog()
        view, ctx = await open_view(mc, "gibtsnicht")
        assert labels(view) == [t("button.pl_save_queue"), t("button.pl_import")]
        assert ctx.sent[0][1]["content"] == t("error.pl_not_found", name="gibtsnicht")
        assert ctx.sent[0][1]["embed"].description == t("embed.pl_overview_empty")

    asyncio.run(run())


def test_menu_read_only_list_has_no_edit_buttons(store):
    async def run():
        qio.LAST_QUEUE_FILE.write_text(json.dumps([list(A)]), encoding="utf-8")
        view, _ = await open_view(make_cog(), "last")
        assert labels(view) == [
            t("button.pl_play"), t("button.pl_queue"), t("button.pl_shuffle"), "◀", "▶", t("button.pl_back")]

    asyncio.run(run())


def test_menu_remove_track_and_two_click_delete(store):
    async def run():
        tracks = [(f"https://example.invalid/{i}", f"Song {i}") for i in range(TRACKS_PER_PAGE + 3)]
        write(store, "party", tracks)
        mc = make_cog()
        view, _ = await open_view(mc, "party")
        remove = next(item for item in view.children if getattr(item, "label", None) == t("button.pl_remove_track"))
        assert remove.disabled   # erst nach einer Auswahl

        view.page = 1
        view._render()
        assert [o.label for o in view._track_select.options] == [f"{i + 1}. Song {i}" for i in range(15, 18)]
        view._track_select._values = ["16"]
        await view._track_select.callback(FakeInteraction())
        inter = await click(view, "button.pl_remove_track")
        assert len(read(store, "party")) == len(tracks) - 1 and tracks[16] not in read(store, "party")
        assert inter.followups == [(t("status.pl_track_removed", title="Song 16", name="party"), {"ephemeral": True})]

        await click(view, "button.pl_delete")
        assert (store / "party.json").exists()   # erster Klick fragt nur nach
        inter = await click(view, "button.pl_delete_confirm")
        assert not (store / "party.json").exists() and view.info is None
        assert inter.followups == [(t("status.pl_deleted", name="party"), {"ephemeral": False})]

    asyncio.run(run())


def test_menu_delete_and_rename_respect_the_admin_role(store, monkeypatch):
    async def run():
        import config

        monkeypatch.setattr(config, "ADMIN_ROLE_ID", 4711, raising=False)
        write(store, "party", [A])
        view, _ = await open_view(make_cog(), "party")
        for key in ("button.pl_delete", "button.pl_rename"):
            inter = await click(view, key)
            assert inter.sent == [(t("error.admin_required"), {"ephemeral": True})] and inter.modals == []
        assert (store / "party.json").exists() and not view.confirm_delete

    asyncio.run(run())


# ---------------------------------------------------------------------------
# !saveq läuft über pl_op_save_queue (Audit 2026-12-23, B-14)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["play", "Favs", "last"])
def test_saveq_lehnt_gesperrte_namen_ab(monkeypatch, tmp_path, name):
    monkeypatch.setattr(qio, "PLAYLISTS_DIR", tmp_path)
    mc, ctx = build_cog(), FakeCtx()
    mc.queue.append(("https://x/a", "A"))
    asyncio.run(MusicCommands.saveq.callback(mc, ctx, name=name))
    assert list(tmp_path.iterdir()) == []
    assert ctx.texts == [t("error.pl_name_reserved", name=name)]


def test_saveq_ueberschreibt_trotz_anderer_schreibweise(monkeypatch, tmp_path):
    monkeypatch.setattr(qio, "PLAYLISTS_DIR", tmp_path)
    (tmp_path / "party.json").write_text("[]", encoding="utf-8")
    mc = build_cog()
    mc.queue.append(("https://x/a", "A"))
    asyncio.run(MusicCommands.saveq.callback(mc, FakeCtx(), name="Party"))
    assert [p.name for p in tmp_path.iterdir()] == ["party.json"]
    assert json.loads((tmp_path / "party.json").read_text(encoding="utf-8")) == [["https://x/a", "A"]]


def test_saveq_wartet_auf_den_playlist_lock(monkeypatch, tmp_path):
    """Ohne den Lock ging bei gleichzeitigem !pl add eine der Änderungen verloren."""
    monkeypatch.setattr(qio, "PLAYLISTS_DIR", tmp_path)

    async def run():
        mc = build_cog()
        mc.queue.append(("https://x/a", "A"))
        async with mc._playlist_lock():
            task = asyncio.create_task(MusicCommands.saveq.callback(mc, FakeCtx(), name="party"))
            await asyncio.sleep(0.05)
            assert not (tmp_path / "party.json").exists()
        await task
        assert (tmp_path / "party.json").exists()

    asyncio.run(run())
