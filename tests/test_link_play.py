"""Nackter YouTube-Link im Bot-Channel: was zählt als „nur ein Link“?"""
import pytest

from utils.link_play import bare_youtube_link, without_mix

ID = "dQw4w9WgXcQ"
WATCH = f"https://www.youtube.com/watch?v={ID}"


@pytest.mark.parametrize("content", [
    WATCH,
    f"  {WATCH}\n",
    f"<{WATCH}>",
    f"https://youtu.be/{ID}?si=abc_DEF-123",
    f"https://m.youtube.com/watch?app=desktop&v={ID}&t=42s",
    f"https://music.youtube.com/watch?v={ID}&si=x",
    f"https://www.youtube.com/shorts/{ID}",
    f"https://www.youtube.com/live/{ID}?feature=share",
    f"{WATCH}&list=RD{ID}&start_radio=1",   # Mix: nur der Song, nicht die Liste
])
def test_video_link_wird_zur_schlichten_watch_url(content):
    assert bare_youtube_link(content) == WATCH


@pytest.mark.parametrize("tail", ["&list=RDdQw4w9WgXcQ&start_radio=1&pp=oAcB", "&list=RDMMdQw4w9WgXcQ"])
def test_mix_link_wird_zum_einzelnen_song(tail):
    assert without_mix(WATCH + tail) == WATCH


@pytest.mark.parametrize("eingabe", [
    f"{WATCH}&list=PLabcdefghijk",               # Song aus einer echten Playlist
    f"{WATCH}&list=RDCLAK5uy_abc",               # feste YouTube-Music-Playlist
    "https://www.youtube.com/playlist?list=PLabcdefghijk",
    "https://www.youtube.com/playlist?list=RDCLAK5uy_abc",
    "bohemian rhapsody", WATCH,
])
def test_playlists_und_suchen_bleiben_unveraendert(eingabe):
    assert without_mix(eingabe) == eingabe


@pytest.mark.parametrize("content", [
    "", None, "hallo",
    f"schau mal {WATCH}",
    f"{WATCH} geil",
    f"{WATCH} {WATCH}",
    f"!p {WATCH}",
    "https://www.youtube.com/playlist?list=PLabcdefghijk",
    "https://www.youtube.com/@irgendwer",
    "https://open.spotify.com/track/abc",
    f"https://evil.example/watch?v={ID}",
    f"https://youtube.com.evil.example/watch?v={ID}",
])
def test_alles_andere_bleibt_eine_normale_nachricht(content):
    assert bare_youtube_link(content) is None
