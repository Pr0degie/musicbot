"""PlaylistMixin: gespeicherte Playlists verwalten und abspielen (!playlist / !pl).

Baut auf dem saveq-Format auf (data/playlists/<name>.json, Liste von
[url, titel]-Paaren) – !saveq/!loadq/!lists bleiben daneben bestehen,
!saveq speichert über pl_op_save_queue. Zwei Sonderlisten stehen mit im Menü:
die Favoriten (``favs``, bearbeitbar) und die Queue der letzten Session
(``last``, nur abspielbar).

Aufbau: Die ``pl_op_*``-Methoden sind der Kern – sie ändern eine Playlist und
geben den Meldungstext zurück bzw. werfen ``PlaylistError``. Die Textbefehle
senden ihn in den Channel, das Button-Menü (views/playlist_view.py) zeigt ihn
nur dem Klickenden. Alles, was die Wiedergabe anfasst (abspielen, einreihen,
mischen), läuft dagegen immer als Befehl – auch aus dem Menü heraus –, damit
Voice-Join, Radio-Übernahme und REQUIRE_SAME_VOICE an genau einer Stelle
stehen.

Per Mehrfachvererbung in MusicCommands eingebunden.
"""

import asyncio
import json
import os
import random
from collections import deque
from typing import NamedTuple

import discord
from discord.ext import commands

import cogs.music_queue_io as qio
from cogs.music_enqueue import _YTDLP_FAILED, search_query
from utils.checks import check_admin, check_same_voice
from utils.files import safe_unlink
from utils.i18n import t
from utils.logger import logger
from utils.text import clean_title
from utils.url_check import enforce_url_policy

FAVS = "favs"
LAST = "last"
_FAV_ALIASES = frozenset({"fav", "favs", "favoriten", "favorites"})
# Unterbefehle von !pl – als Playlist-Name gesperrt, sonst wäre `!pl <name>`
# (Detailansicht öffnen) für diese Namen nicht erreichbar.
_SUBCOMMAND_NAMES = frozenset({
    "play", "queue", "load", "shuffle", "mix", "save", "add", "remove", "rm",
    "delete", "del", "rename", "import",
})
RESERVED_NAMES = _FAV_ALIASES | _SUBCOMMAND_NAMES | {LAST}


class PlaylistInfo(NamedTuple):
    key: str            # Name, unter dem !pl die Liste anspricht ("party", "favs", "last")
    label: str          # Anzeigename
    kind: str           # "file" | "favs" | "last"
    count: int | None   # None = Datei unlesbar

    @property
    def editable(self) -> bool:
        """Titel hinzufügen/entfernen möglich?"""
        return self.kind in ("file", "favs")

    @property
    def manageable(self) -> bool:
        """Umbenennen/Löschen möglich?"""
        return self.kind == "file"


class PlaylistError(Exception):
    """Erwartbarer Fehlschlag einer Playlist-Aktion; ``text`` ist die fertige Meldung."""

    def __init__(self, key: str, **fmt):
        super().__init__(key)
        self.text = t(key, **fmt)


def safe_name(name) -> str:
    """Erlaubte Zeichen wie bei !saveq: Buchstaben, Ziffern, ``-``, ``_``, Leerzeichen."""
    return "".join(c for c in (name or "") if c.isalnum() or c in "-_ ").strip()


def _find_file(name: str):
    """Pfad der Playlist-Datei, Groß-/Kleinschreibung egal (auch unter Linux).
    None, wenn es sie nicht gibt. Blockierend – via asyncio.to_thread."""
    wanted = name.lower()
    for path in sorted(qio.PLAYLISTS_DIR.glob("*.json")):
        if path.stem.lower() == wanted:
            return path
    return None


def _read_tracks(path) -> list | None:
    """Titel einer Datei im saveq-Format. None = Datei fehlt, ValueError =
    unlesbar oder falsches Format. Blockierend – via asyncio.to_thread."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        raise ValueError(str(e)) from e
    if not qio._is_valid_playlist(data):
        raise ValueError("format")
    return [(url, clean_title(title)) for url, title in data]   # alte Dateien tragen noch Roh-Titel


def _write_tracks(path, tracks) -> None:
    """Blockierend – via asyncio.to_thread."""
    qio._write_playlist(path, [[url, title] for url, title in tracks])


def _rename_file(old, new) -> None:
    """Blockierend – via asyncio.to_thread. os.replace kann auch reine
    Groß-/Kleinschreibungs-Änderungen (Windows)."""
    os.replace(old, new)


def _esc(text) -> str:
    return discord.utils.escape_markdown(str(text))


class PlaylistMixin:
    # Klassen-Default für Tests, die den Cog per __new__ bauen.
    _pl_lock = None

    def _playlist_lock(self) -> asyncio.Lock:
        """Serialisiert Lesen-Ändern-Schreiben einer Playlist-Datei – zwei
        gleichzeitige Klicks dürfen sich nicht gegenseitig überschreiben."""
        if self._pl_lock is None:
            self._pl_lock = asyncio.Lock()
        return self._pl_lock

    # ------------------------------------------------------------------
    # Lesen
    # ------------------------------------------------------------------

    async def _pl_overview(self) -> list:
        """Alle Listen fürs Menü: gespeicherte Playlists (nach Name), dann
        Favoriten und letzte Session, sofern sie Titel haben."""
        saved = await asyncio.to_thread(qio._saved_queues)
        infos = [
            PlaylistInfo(name, name, "file", count)
            for name, count in saved
            if name.lower() not in _FAV_ALIASES and name.lower() != LAST   # von den Sonderlisten verdeckt
        ]
        favs = len(self._fav_list())
        if favs:
            infos.append(PlaylistInfo(FAVS, t("pl.favorites_label"), "favs", favs))
        try:
            last = await asyncio.to_thread(_read_tracks, qio.LAST_QUEUE_FILE)
        except ValueError:
            last = None
        if last:
            infos.append(PlaylistInfo(LAST, t("pl.last_label"), "last", len(last)))
        return infos

    async def _pl_load(self, name) -> tuple:
        """(PlaylistInfo, Titel-Liste) zu einem Namen – PlaylistError, wenn es
        die Liste nicht gibt oder die Datei kaputt ist."""
        wanted = safe_name(name)
        low = wanted.lower()
        if not wanted:
            raise PlaylistError("error.invalid_name")
        if low in _FAV_ALIASES:
            tracks = list(self._fav_list())
            return PlaylistInfo(FAVS, t("pl.favorites_label"), "favs", len(tracks)), tracks
        if low == LAST:
            path, kind, label = qio.LAST_QUEUE_FILE, "last", t("pl.last_label")
        else:
            path = await asyncio.to_thread(_find_file, wanted)
            if path is None:
                raise PlaylistError("error.pl_not_found", name=_esc(wanted))
            kind, label = "file", path.stem
        try:
            tracks = await asyncio.to_thread(_read_tracks, path)
        except ValueError:
            raise PlaylistError("error.playlist_invalid", name=_esc(label)) from None
        if tracks is None:
            raise PlaylistError("error.pl_not_found", name=_esc(wanted))
        key = LAST if kind == "last" else label
        return PlaylistInfo(key, label, kind, len(tracks)), tracks

    async def _pl_split(self, args) -> tuple:
        """Zerlegt ``<name> [rest]``: der längste Anfang, der eine vorhandene
        Liste benennt, ist der Name (Namen dürfen Leerzeichen enthalten).
        Kennt der Bot keine davon, gilt das erste Wort als Name."""
        text = " ".join((args or "").split())
        if not text:
            return "", ""
        known = {FAVS, LAST} | _FAV_ALIASES | {info.key for info in await self._pl_overview()}
        low = text.lower()
        for name in sorted(known, key=len, reverse=True):
            n = name.lower()
            if low == n or low.startswith(n + " "):
                return text[:len(name)], text[len(name):].strip()
        first, _, rest = text.partition(" ")
        return first, rest.strip()

    # ------------------------------------------------------------------
    # Ändern – geben den Meldungstext zurück oder werfen PlaylistError
    # ------------------------------------------------------------------

    def _pl_new_name(self, name) -> str:
        wanted = safe_name(name)
        if not wanted:
            raise PlaylistError("error.invalid_name")
        if wanted.lower() in RESERVED_NAMES:
            raise PlaylistError("error.pl_name_reserved", name=_esc(wanted))
        return wanted

    async def pl_op_store(self, name, tracks, *, overwrite: bool, done_key: str) -> str:
        """Schreibt eine Titel-Liste als Playlist ``name``."""
        wanted = self._pl_new_name(name)
        tracks = list(tracks)[:self.HARD_PLAYLIST_LIMIT]
        if not tracks:
            raise PlaylistError("error.nothing_to_save")
        async with self._playlist_lock():
            existing = await asyncio.to_thread(_find_file, wanted)
            if existing is not None and not overwrite:
                raise PlaylistError("error.pl_exists", name=_esc(existing.stem))
            path = existing if existing is not None else qio.PLAYLISTS_DIR / f"{wanted}.json"
            await asyncio.to_thread(_write_tracks, path, tracks)
        logger.info(f"[Playlist] Gespeichert: {path.stem} ({len(tracks)} Titel)")
        return t(done_key, name=_esc(path.stem), count=len(tracks))

    async def pl_op_save_queue(self, name) -> str:
        """Laufenden Song + Queue als Playlist speichern (wie !saveq, überschreibt)."""
        tracks = []
        if self.current_track and not self.is_radio:
            url, title, *_ = self.current_track
            tracks.append((url, title))
        tracks.extend((url, title) for url, title in self.queue)
        return await self.pl_op_store(name, tracks, overwrite=True, done_key="status.queue_saved")

    async def pl_op_add(self, name, url, title) -> str:
        """Einen Titel ans Ende der Liste hängen (Favoriten: wie ⭐)."""
        async with self._playlist_lock():
            info, tracks = await self._pl_load(name)
            if not info.editable:
                raise PlaylistError("error.pl_readonly", name=_esc(info.label))
            if any(known == url for known, _ in tracks):
                return t("status.pl_track_exists", title=_esc(title), name=_esc(info.label))
            if len(tracks) >= self.HARD_PLAYLIST_LIMIT:
                raise PlaylistError("error.pl_full", name=_esc(info.label), limit=self.HARD_PLAYLIST_LIMIT)
            if info.kind == "favs":
                self._fav_list().append((url, title))
                self._schedule_favorites_save()
            else:
                path = await asyncio.to_thread(_find_file, info.key)
                await asyncio.to_thread(_write_tracks, path, tracks + [(url, title)])
        logger.info(f"[Playlist] {info.label}: hinzugefügt – {title}")
        return t("status.pl_track_added", title=_esc(title), name=_esc(info.label), count=len(tracks) + 1)

    async def pl_op_remove(self, name, number, expected_url=None) -> str:
        """Titel Nummer ``number`` (ab 1) entfernen. ``expected_url``: das Menü
        nennt den Titel, den es an dieser Stelle zeigt – hat sich die Liste
        inzwischen verschoben, wird der richtige gesucht statt ein falscher gelöscht."""
        async with self._playlist_lock():
            info, tracks = await self._pl_load(name)
            if not info.editable:
                raise PlaylistError("error.pl_readonly", name=_esc(info.label))
            index = number - 1
            if expected_url is not None and not (0 <= index < len(tracks) and tracks[index][0] == expected_url):
                index = next((i for i, (url, _) in enumerate(tracks) if url == expected_url), -1)
            if not 0 <= index < len(tracks):
                raise PlaylistError("error.pl_invalid_number", name=_esc(info.label), count=len(tracks))
            url, title = tracks.pop(index)
            if info.kind == "favs":
                favs = self._fav_list()
                favs[:] = [fav for fav in favs if fav[0] != url]
                self._schedule_favorites_save()
            else:
                path = await asyncio.to_thread(_find_file, info.key)
                await asyncio.to_thread(_write_tracks, path, tracks)
        logger.info(f"[Playlist] {info.label}: entfernt – {title}")
        return t("status.pl_track_removed", title=_esc(title), name=_esc(info.label))

    async def pl_op_delete(self, name) -> str:
        async with self._playlist_lock():
            info, _ = await self._pl_load(name)
            if not info.manageable:
                raise PlaylistError("error.pl_readonly", name=_esc(info.label))
            path = await asyncio.to_thread(_find_file, info.key)
            await asyncio.to_thread(safe_unlink, path)
        logger.info(f"[Playlist] Gelöscht: {info.label}")
        return t("status.pl_deleted", name=_esc(info.label))

    async def pl_op_rename(self, old, new) -> str:
        wanted = self._pl_new_name(new)
        async with self._playlist_lock():
            info, _ = await self._pl_load(old)
            if not info.manageable:
                raise PlaylistError("error.pl_readonly", name=_esc(info.label))
            path = await asyncio.to_thread(_find_file, info.key)
            clash = await asyncio.to_thread(_find_file, wanted)
            if clash is not None and clash != path:
                raise PlaylistError("error.pl_exists", name=_esc(clash.stem))
            await asyncio.to_thread(_rename_file, path, path.with_name(f"{wanted}.json"))
        logger.info(f"[Playlist] Umbenannt: {info.label} → {wanted}")
        return t("status.pl_renamed", old=_esc(info.label), new=_esc(wanted))

    # ------------------------------------------------------------------
    # Wiedergabe
    # ------------------------------------------------------------------

    async def _pl_start(self, ctx, name, mode: str):
        """``play``: Queue ersetzen und sofort starten. ``shuffle``: dasselbe,
        gemischt. ``queue``: hinten anhängen (wie !loadq)."""
        try:
            info, tracks = await self._pl_load(name)
        except PlaylistError as e:
            await ctx.send(e.text)
            return
        if not tracks:
            await ctx.send(t("error.pl_empty", name=_esc(info.label)))
            return
        if len(tracks) > self.HARD_PLAYLIST_LIMIT:
            if info.kind != "favs":   # wie !loadq; Favoriten kürzt auch !favs play
                await ctx.send(t("error.playlist_too_large", name=_esc(info.label), limit=self.HARD_PLAYLIST_LIMIT))
                return
            tracks = tracks[:self.HARD_PLAYLIST_LIMIT]
        replace = mode in ("play", "shuffle")
        # Einreihen darf jeder. Ersetzen stoppt den laufenden Song, und bei
        # laufendem Radio endet der Sender – beides Wiedergabe-Stopps.
        if (replace or self.is_radio) and not await check_same_voice(ctx):
            return
        if not await self._ensure_voice(ctx):
            return
        was_radio = self.is_radio
        await self._stop_radio_for_takeover(ctx)
        if mode == "shuffle":
            random.shuffle(tracks)
        logger.info(f"[Playlist] {info.label}: {mode} ({len(tracks)} Titel)")
        if not replace:
            self.queue.extend(tracks)
            if not self.is_playing:
                self.dl.prime_first_hit(*self.queue[0])   # Schnellstart wie bei !loadq
            await ctx.send(t("status.queue_loaded", name=_esc(info.label), count=len(tracks)))
            await self._start_or_prefetch(ctx)
            return
        self._evict_autoplay_song()   # sonst schöbe Autoplay seinen Song zwischen die Playlist
        self.queue = deque(tracks)
        key = "status.pl_shuffled" if mode == "shuffle" else "status.pl_playing"
        await ctx.send(t(key, name=_esc(info.label), count=len(tracks)))
        await self._advance_to_front(ctx, was_radio)

    async def _pl_lookup_track(self, ctx, query):
        """(url, titel) zu URL oder Suchbegriff – None, wenn die Fehlermeldung
        schon gesendet ist. Reiht nichts ein und spielt nichts ab."""
        if query.startswith("http"):
            if not await enforce_url_policy(ctx, query):
                return None
            return await self._fetch_single_track_info(ctx, query, "Playlist")
        results = await self._extract_info_or_report(
            ctx, search_query(query), "search",
            status_key="status.searching", timeout_key="error.search_timeout",
            error_key="error.search_error", log_msg="[Playlist] Fehler bei Suche",
        )
        if results is _YTDLP_FAILED:
            return None
        entries = results.get("entries") or []
        if not entries:
            await ctx.send(t("error.no_results"))
            return None
        first = entries[0]
        return (first.get("webpage_url") or first.get("url"),
                clean_title(first.get("title", t("misc.unknown_title"))))

    @staticmethod
    async def _pl_reply(ctx, op):
        """Führt eine pl_op_* aus und schreibt das Ergebnis in den Channel."""
        try:
            text = await op
        except PlaylistError as e:
            text = e.text
        await ctx.send(text)

    # ------------------------------------------------------------------
    # Befehle
    # ------------------------------------------------------------------

    @commands.group(name="playlist", aliases=["pl"], invoke_without_command=True, usage="!pl [name]")
    async def playlist(self, ctx, *, name: str = None):
        """Playlist-Menü mit Buttons. !pl <name> öffnet direkt eine Playlist."""
        from views.playlist_view import PlaylistView

        view = PlaylistView(self, ctx)
        await view.send(name)

    @playlist.command(name="play", usage="!pl play <name>")
    async def pl_play(self, ctx, *, name: str = None):
        """Playlist sofort abspielen – ersetzt die Queue."""
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        await self._pl_start(ctx, name, "play")

    @playlist.command(name="shuffle", aliases=["mix"], usage="!pl shuffle <name>")
    async def pl_shuffle(self, ctx, *, name: str = None):
        """Playlist gemischt abspielen – ersetzt die Queue."""
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        await self._pl_start(ctx, name, "shuffle")

    @playlist.command(name="queue", aliases=["load"], usage="!pl queue <name>")
    async def pl_queue(self, ctx, *, name: str = None):
        """Playlist hinten an die Queue hängen."""
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        await self._pl_start(ctx, name, "queue")

    @playlist.command(name="save", usage="!pl save <name>")
    async def pl_save(self, ctx, *, name: str = None):
        """Laufenden Song + Queue als Playlist speichern."""
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        await self._pl_reply(ctx, self.pl_op_save_queue(name))

    @playlist.command(name="add", usage="!pl add <name> [url/suche]")
    async def pl_add(self, ctx, *, args: str = None):
        """Laufenden Song (oder URL/Suchtreffer) zur Playlist hinzufügen."""
        name, query = await self._pl_split(args)
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        if query:
            track = await self._pl_lookup_track(ctx, query)
            if track is None:
                return
            url, title = track
        elif self.is_radio or not self.current_track:
            await ctx.send(t("error.no_active_song"))
            return
        else:
            url, title, *_ = self.current_track
        await self._pl_reply(ctx, self.pl_op_add(name, url, title))

    @playlist.command(name="remove", aliases=["rm"], usage="!pl remove <name> <nr>")
    async def pl_remove(self, ctx, *, args: str = None):
        """Titel Nummer <nr> aus der Playlist entfernen."""
        name, _, number = (args or "").strip().rpartition(" ")
        if not name.strip() or not number.isdigit():
            await ctx.send(t("error.pl_usage"))
            return
        await self._pl_reply(ctx, self.pl_op_remove(name, int(number)))

    @playlist.command(name="delete", aliases=["del"], usage="!pl delete <name>")
    async def pl_delete(self, ctx, *, name: str = None):
        """Playlist löschen (ADMIN_ROLE_ID, falls gesetzt)."""
        if not name:
            await ctx.send(t("error.pl_usage"))
            return
        if not await check_admin(ctx):
            return
        await self._pl_reply(ctx, self.pl_op_delete(name))

    @playlist.command(name="rename", usage="!pl rename <alt> <neu>")
    async def pl_rename(self, ctx, *, args: str = None):
        """Playlist umbenennen (ADMIN_ROLE_ID, falls gesetzt)."""
        old, new = await self._pl_split(args)
        if not old or not new:
            await ctx.send(t("error.pl_usage"))
            return
        if not await check_admin(ctx):
            return
        await self._pl_reply(ctx, self.pl_op_rename(old, new))

    @playlist.command(name="import", usage="!pl import <playlist-url> [name]")
    async def pl_import(self, ctx, url: str = None, *, name: str = None):
        """YouTube-Playlist als eigene Playlist speichern, ohne sie abzuspielen."""
        if not url or not url.startswith("http"):
            await ctx.send(t("error.pl_usage"))
            return
        if not await enforce_url_policy(ctx, url):
            return
        info = await self._extract_info_or_report(
            ctx, url, "playlist",
            status_key="status.processing", timeout_key="error.processing_timeout",
            error_key="error.url_error", log_msg="[Playlist] Fehler beim Import",
        )
        if info is _YTDLP_FAILED:
            return
        entries = list(info.get("entries") or [])
        if not entries:
            await ctx.send(t("error.pl_import_no_playlist"))
            return
        tracks = []
        for entry in entries:
            entry_url = entry.get("webpage_url") or entry.get("url")
            if entry_url:
                tracks.append((entry_url, clean_title(entry.get("title", t("misc.unknown_title")))))
        if len(tracks) > self.HARD_PLAYLIST_LIMIT:
            await ctx.send(t("error.playlist_limit", limit=self.HARD_PLAYLIST_LIMIT))
        await self._pl_reply(ctx, self.pl_op_store(
            name or info.get("title") or "", tracks, overwrite=False, done_key="status.pl_imported"))
