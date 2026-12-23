"""Tests für die In-Flight-Registry: pro URL maximal ein schreibender Download.

Kollisionswege, die die Registry schließen muss (alle mit echten
asyncio-Tasks und gemockten ydl-Instanzen, Callcounts als Doppel-Nachweis):
  a) resolve_track während lebendem Progressiv-Task → adoptiert, kein
     zweiter Download-Start
  b) force_download bei lebendem Task → awaitet statt parallel zu laden
  c) Übergang zum Autoplay-Song, dessen Prefetch noch lädt → kein Doppel
  d) _start_progressive zweimal für dieselbe URL → derselbe Task
  e) Leiche (Registry leer, is_incomplete=True) → heutiges Aufräumverhalten
"""

import asyncio
from pathlib import Path

import pytest

import cogs.downloader_cleanup as dlmod
from cogs.downloader import PROGRESSIVE_MIN_BYTES, Downloader

URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


class FakeYdl:
    """Haupt-Instanz-Ersatz: Metadaten + Zielpfad; download() zählt Aufrufe."""

    def __init__(self, info, filename):
        self._info = info
        self._filename = filename
        self.download_calls = []

    def extract_info(self, url, download=False):
        return self._info

    def prepare_filename(self, info):
        return str(self._filename)

    def download(self, urls):
        self.download_calls.append(urls)
        Path(self._filename).write_bytes(b"\0" * 4096)


class CountingWriter:
    """Progressiv-Instanz-Ersatz: download() schreibt die Zieldatei und zählt."""

    def __init__(self, target, write_bytes, linger=0.0):
        self.target = Path(target)
        self.write_bytes = write_bytes
        self.linger = linger
        self.calls = []

    def download(self, urls):
        import time
        self.calls.append(urls)
        self.target.write_bytes(b"\0" * self.write_bytes)
        if self.linger:
            time.sleep(self.linger)


def make_dl(info, filename, writer=None):
    dl = Downloader.__new__(Downloader)
    dl.audio_format = "webm"
    dl._url_cache = {URL: info}
    dl._cache_timestamps = {}
    dl._pending_resolves = {}
    dl._progressive = {}
    dl._progressive_files = {}
    dl._incomplete_files = set()
    dl._progressive_blocked = {}
    dl._inflight = {}
    dl.ydl = FakeYdl(info, filename)
    dl._make_progressive_ydl = (lambda: writer) if writer is not None else None
    return dl


def short_info(**extra):
    return {"title": "Kurz", "duration": 180, "ext": "webm",
            "url": "https://cdn.example/stream", "webpage_url": URL, **extra}


# ---------------------------------------------------------------------------
# a) Lebender Progressiv-Task wird adoptiert – kein zweiter Download
# ---------------------------------------------------------------------------

def test_resolve_adopts_running_progressive_without_second_download(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    target = tmp_path / "song.webm"
    writer = CountingWriter(target, write_bytes=PROGRESSIVE_MIN_BYTES + 1024, linger=0.3)
    dl = make_dl(short_info(), target, writer)

    async def run():
        task = dl._start_progressive(URL, short_info(), target, "Kurz")
        await asyncio.sleep(0.05)          # Download anlaufen lassen
        result = await dl.resolve_track(URL, "Kurz")
        await task
        return result

    _, filename, _, _ = asyncio.run(run())

    assert filename == target
    assert writer.calls == [[URL]]         # genau EIN Download-Start
    assert dl.ydl.download_calls == []     # und keiner über die Haupt-Instanz


# ---------------------------------------------------------------------------
# b) force_download bei lebendem Task → awaitet statt parallel zu laden
# ---------------------------------------------------------------------------

def test_force_download_awaits_running_task_instead_of_parallel(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    target = tmp_path / "song.webm"
    dl = make_dl(short_info(), target)

    async def run():
        async def running_download():
            await asyncio.sleep(0.05)
            target.write_bytes(b"\0" * 4096)

        task = asyncio.create_task(running_download())
        dl._register_inflight(URL, "Queue-Prefetch", "Kurz", task=task)
        return await dl.resolve_track(URL, "Kurz", force_download=True)

    _, filename, _, _ = asyncio.run(run())

    assert filename == target
    assert dl.ydl.download_calls == []     # der lebende Task WAR der Download


def test_force_download_loads_itself_when_task_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    target = tmp_path / "song.webm"
    dl = make_dl(short_info(), target)

    async def run():
        async def dying_download():
            await asyncio.sleep(0.05)
            raise RuntimeError("Download kaputt")

        task = asyncio.create_task(dying_download())
        dl._register_inflight(URL, "Queue-Prefetch", "Kurz", task=task)
        return await dl.resolve_track(URL, "Kurz", force_download=True)

    _, filename, _, _ = asyncio.run(run())

    assert filename == target
    assert dl.ydl.download_calls == [[URL]]   # erst nach dem Scheitern selbst geladen


# ---------------------------------------------------------------------------
# c) Autoplay-Prefetch lädt noch → resolve_track wartet statt doppelt zu laden
# ---------------------------------------------------------------------------

def test_resolve_waits_for_running_autoplay_prefetch(tmp_path):
    target = tmp_path / "song.webm"
    dl = make_dl(short_info(), target)     # _make_progressive_ydl=None: Neustart würde krachen

    async def run():
        async def autoplay_prefetch():
            await asyncio.sleep(0.05)
            target.write_bytes(b"\0" * 4096)

        task = asyncio.create_task(autoplay_prefetch())
        dl._register_inflight(URL, "Autoplay-Prefetch", "Kurz", task=task)
        return await dl.resolve_track(URL, "Kurz")

    _, filename, _, _ = asyncio.run(run())

    assert isinstance(filename, Path)
    assert filename == target              # Datei des Prefetch übernommen
    assert dl.ydl.download_calls == []     # kein eigener (Doppel-)Download


# ---------------------------------------------------------------------------
# d) _start_progressive ist idempotent: zweimal dieselbe URL → derselbe Task
# ---------------------------------------------------------------------------

def test_start_progressive_twice_returns_same_task(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    target = tmp_path / "song.webm"
    writer = CountingWriter(target, write_bytes=PROGRESSIVE_MIN_BYTES + 1024, linger=0.2)
    dl = make_dl(short_info(), target, writer)

    async def run():
        task1 = dl._start_progressive(URL, short_info(), target, "Kurz")
        task2 = dl._start_progressive(URL, short_info(), target, "Kurz")
        assert task2 is task1              # kein Waisen-Task, kein zweiter Writer
        await task1

    asyncio.run(run())

    assert writer.calls == [[URL]]         # genau EIN Download


# ---------------------------------------------------------------------------
# e) Leiche: Registry leer + is_incomplete → heutiges Aufräumverhalten
# ---------------------------------------------------------------------------

def test_corpse_without_living_task_is_cleaned_and_redownloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    target = tmp_path / "song.webm"
    target.write_bytes(b"\0" * 512)        # Rest eines gescheiterten Laufs
    writer = CountingWriter(target, write_bytes=10 * 1024)
    dl = make_dl(short_info(), target, writer)
    dl._incomplete_files.add(target.resolve())
    assert dl._inflight == {}              # explizit: kein lebender Task

    async def run():
        result = await dl.resolve_track(URL, "Kurz")
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        return result

    _, filename, _, _ = asyncio.run(run())

    assert filename == target
    assert target.stat().st_size == 10 * 1024   # neu geladen, nicht die Leiche
    assert not dl.is_incomplete(target)
    assert writer.calls == [[URL]]


# ---------------------------------------------------------------------------
# f) Cancel des Prefetch-Aufrufers: Worker-Thread schreibt weiter → Registry
#    muss den Writer behalten, bis der Download wirklich fertig ist
# ---------------------------------------------------------------------------

def test_prefetch_cancel_keeps_writer_registered_until_thread_done(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    import threading
    from collections import deque

    target = tmp_path / "song.webm"
    dl = make_dl(short_info(), target)
    started = threading.Event()
    release = threading.Event()

    def slow_download(urls):
        dl.ydl.download_calls.append(urls)
        started.set()
        assert release.wait(timeout=5), "Test-Deadlock: release wurde nie gesetzt"
        Path(target).write_bytes(b"\0" * 4096)

    dl.ydl.download = slow_download

    async def run():
        queue = deque([(URL, "Kurz")])
        outer = asyncio.create_task(dl.prefetch_next(queue, 0))
        while not started.is_set():          # Worker-Thread schreibt jetzt
            await asyncio.sleep(0.01)
        outer.cancel()                       # play_next/!clear/Queue-Umbau
        await asyncio.gather(outer, return_exceptions=True)

        # Kern von ADR 0002 (Cancel-Pfad): solange der Thread schreibt,
        # meldet die Registry einen lebenden Writer …
        assert dl.inflight_download(URL) is not None, \
            "Cancel darf den Writer nicht deregistrieren, solange der Thread schreibt"
        # … und ein neuer Prefetch derselben URL startet KEINEN zweiten Download.
        await dl.prefetch_next(deque([(URL, "Kurz")]), 0)
        assert len(dl.ydl.download_calls) == 1

        release.set()                        # Download zu Ende laufen lassen
        entry = dl.inflight_download(URL)
        assert entry is not None
        await asyncio.gather(entry[0], return_exceptions=True)
        assert dl.inflight_download(URL) is None, "nach Thread-Ende muss die Registry leer sein"
        assert target.exists()

    asyncio.run(run())


# ---------------------------------------------------------------------------
# g) Registry hält den EINZELNEN Download-Task pro URL, nicht den Sammel-Task:
#    resolve_track für Song A darf nicht am Download von Song B hängen
# ---------------------------------------------------------------------------

def test_registry_holds_per_url_task_not_batch_task(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    import threading
    from collections import deque

    url_b = "https://www.youtube.com/watch?v=bbbbbbbbbbb"
    target_a = tmp_path / "a.webm"
    target_b = tmp_path / "b.webm"
    info_a = short_info()
    info_b = {**short_info(), "title": "Zwei", "webpage_url": url_b}
    dl = make_dl(info_a, target_a)
    dl._url_cache[url_b] = info_b
    dl.ydl.prepare_filename = lambda info: str(target_b if info is info_b else target_a)
    a_started = threading.Event()
    a_release = threading.Event()
    b_release = threading.Event()

    def download(urls):
        dl.ydl.download_calls.append(urls)
        if urls == [url_b]:
            assert b_release.wait(timeout=5), "Test-Deadlock: b_release wurde nie gesetzt"
            target_b.write_bytes(b"\0" * 4096)
        else:
            a_started.set()
            assert a_release.wait(timeout=5), "Test-Deadlock: a_release wurde nie gesetzt"
            target_a.write_bytes(b"\0" * 4096)

    dl.ydl.download = download

    async def run():
        queue = deque([(URL, "Kurz"), (url_b, "Zwei")])

        # Sammel-Task wie _prefetch_upcoming: lädt A, dann B (beide event-gesteuert)
        async def batch():
            await dl.prefetch_next(queue, 0)
            await dl.prefetch_next(queue, 1)

        batch_task = asyncio.create_task(batch())
        while not a_started.is_set():
            await asyncio.sleep(0.01)
        # Songwechsel mitten im laufenden Download von A: resolve_track(A) muss
        # NUR auf den Download von A warten – nicht auf den Sammel-Task, der
        # danach noch B lädt (der alte Registry-Eintrag war der Sammel-Task).
        resolve_task = asyncio.create_task(dl.resolve_track(URL, "Kurz"))
        await asyncio.sleep(0.05)            # resolve_task bis zum Warten laufen lassen
        a_release.set()                      # A fertig – B hängt weiterhin am Event
        _, filename, _, _ = await asyncio.wait_for(resolve_task, timeout=2.0)
        assert filename == target_a
        assert not target_b.exists(), "resolve_track(A) hat fälschlich auf den Download von B gewartet"
        b_release.set()
        await batch_task
        assert target_b.exists()

    asyncio.run(run())


# ---------------------------------------------------------------------------
# h) Cancel bzw. Timeout des Autoplay-Prefetch: wie f) – der Worker-Thread
#    schreibt weiter, die Registry muss den Writer bis zum Thread-Ende behalten
# ---------------------------------------------------------------------------

class OneHitYdl:
    """autoplay_ydl-Ersatz: die Suche liefert genau einen Kandidaten (URL)."""

    def extract_info(self, url, download=False):
        return {"entries": [{"url": URL, "title": "Kurz"}]}


def _autoplay_dl_mit_haengendem_download(tmp_path):
    import threading

    target = tmp_path / "song.webm"
    dl = make_dl(short_info(), target)
    dl.autoplay_ydl = OneHitYdl()
    started = threading.Event()
    release = threading.Event()
    downloads = []

    def slow_extract(url, download=False):
        downloads.append((url, download))
        started.set()
        assert release.wait(timeout=5), "Test-Deadlock: release wurde nie gesetzt"
        Path(target).write_bytes(b"\0" * 4096)
        return short_info()

    dl.ydl.extract_info = slow_extract
    return dl, target, started, release, downloads


def test_autoplay_prefetch_cancel_keeps_writer_registered_until_thread_done(tmp_path, monkeypatch):
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    dl, target, started, release, downloads = _autoplay_dl_mit_haengendem_download(tmp_path)

    async def run():
        outer = asyncio.create_task(
            dl.prefetch_autoplay("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Referenz", []))
        while not started.is_set():          # Worker-Thread schreibt jetzt
            await asyncio.sleep(0.01)
        outer.cancel()                       # !eq, !clear, Radio, neuer Trackstart
        await asyncio.gather(outer, return_exceptions=True)

        assert dl.inflight_download(URL) is not None, \
            "Cancel darf den Writer nicht deregistrieren, solange der Thread schreibt"
        # resolve_track wartet auf den lebenden Writer statt selbst zu starten.
        resolving = asyncio.create_task(dl.resolve_track(URL, "Kurz"))
        await asyncio.sleep(0.05)
        assert not resolving.done(), "resolve_track muss den laufenden Download abwarten"

        release.set()                        # Download zu Ende laufen lassen
        _, filename, _, _ = await resolving
        assert filename == target
        assert dl.inflight_download(URL) is None, "nach Thread-Ende muss die Registry leer sein"
        assert downloads == [(URL, True)], "genau ein Download"
        assert dl.ydl.download_calls == []

    asyncio.run(run())


def test_autoplay_prefetch_timeout_keeps_writer_registered(tmp_path, monkeypatch):
    """Nach dem Timeout gibt der Aufrufer auf (None) – der Download läuft
    weiter und bleibt bis zu seinem Ende als Writer registriert."""
    monkeypatch.setattr(dlmod, "DOWNLOADS_MAX_MB", 0)
    import cogs.downloader_prefetch as prefetch_mod
    monkeypatch.setattr(prefetch_mod, "AUTOPLAY_DOWNLOAD_TIMEOUT", 0.05)
    dl, target, started, release, downloads = _autoplay_dl_mit_haengendem_download(tmp_path)

    async def run():
        result = await dl.prefetch_autoplay("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Referenz", [])
        assert result is None
        entry = dl.inflight_download(URL)
        assert entry is not None, "Timeout darf den Writer nicht deregistrieren"

        release.set()
        await asyncio.gather(entry[0], return_exceptions=True)
        assert dl.inflight_download(URL) is None
        assert target.exists()
        assert downloads == [(URL, True)]

    asyncio.run(run())


# ---------------------------------------------------------------------------
# i) Der fremde Download wird gecancelt, während resolve_track auf ihn wartet:
#    das zählt wie sein Scheitern – der Cancel darf nicht auf den Wartenden
#    überspringen (play_next finge ihn nicht, die Wiedergabe bliebe stehen)
# ---------------------------------------------------------------------------

def test_gecancelter_fremder_download_reisst_resolve_track_nicht_mit(tmp_path):
    target = tmp_path / "song.webm"
    dl = make_dl(short_info(ext=None), target)   # ohne ext: kein progressiver Start

    async def run():
        fremd = asyncio.create_task(asyncio.sleep(30))
        dl._register_inflight(URL, "Autoplay-Prefetch", "Kurz", task=fremd)
        resolving = asyncio.create_task(dl.resolve_track(URL, "Kurz"))
        await asyncio.sleep(0.02)            # resolve_track wartet jetzt auf den fremden Task
        fremd.cancel()
        return await resolving

    _, filename, _, _ = asyncio.run(run())

    assert filename == "https://cdn.example/stream"   # Datei fehlt → normaler Stream-Pfad


def test_cancel_des_wartenden_bleibt_ein_cancel_und_trifft_den_download_nicht(tmp_path):
    target = tmp_path / "song.webm"
    dl = make_dl(short_info(ext=None), target)

    async def run():
        fremd = asyncio.create_task(asyncio.sleep(30))
        dl._register_inflight(URL, "Autoplay-Prefetch", "Kurz", task=fremd)
        resolving = asyncio.create_task(dl.resolve_track(URL, "Kurz"))
        await asyncio.sleep(0.02)
        resolving.cancel()                   # der Wartende selbst wird abgebrochen
        results = await asyncio.gather(resolving, return_exceptions=True)
        assert isinstance(results[0], asyncio.CancelledError)
        assert not fremd.done(), "shield: der fremde Download läuft weiter"
        fremd.cancel()
        await asyncio.gather(fremd, return_exceptions=True)

    asyncio.run(run())


@pytest.mark.parametrize("extra", [{"duration": 3 * 3600}, {"duration": None, "is_live": True}])
def test_autoplay_prefetch_laedt_nichts_was_nur_gestreamt_wird(tmp_path, extra):
    """Langes Video oder Livestream (streams_only): die Datei würde nie
    gespielt, der Download hielte den Lock – beim Livestream für immer.
    Der Song kommt trotzdem in die Queue und wird später gestreamt."""
    dl = make_dl(short_info(**extra), tmp_path / "song.webm")
    dl._url_cache = {}                       # Metadaten müssen erst geholt werden
    dl.autoplay_ydl = OneHitYdl()
    calls = []

    def extract(url, download=False):
        calls.append(download)
        return short_info(**extra)

    dl.ydl.extract_info = extract

    async def run():
        result = await dl.prefetch_autoplay("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Referenz", [])
        assert result == (URL, "Kurz")
        assert calls == [False], "nur Metadaten, kein Download"
        assert dl.inflight_download(URL) is None
        assert not dl._download_lock().locked()

    asyncio.run(run())
