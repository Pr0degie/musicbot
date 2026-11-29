"""clean_title: YouTube-Beiwerk wie "(Official Video)" fliegt aus dem Titel,
alles Inhaltliche (Live, Remix, feat., Remastered) bleibt stehen."""

import pytest

from utils.text import clean_title, has_variant_keyword


@pytest.mark.parametrize("raw, expected", [
    # Klammern mit reinem Beiwerk
    ("Rick Astley - Never Gonna Give You Up (Official Video)", "Rick Astley - Never Gonna Give You Up"),
    ("a-ha - Take On Me (Official Video) [Remastered in 4K]", "a-ha - Take On Me [Remastered in 4K]"),
    ("Artist - Song [Official Music Video]", "Artist - Song"),
    ("Artist - Song (Official Audio)", "Artist - Song"),
    ("Artist - Song (Official Lyric Video)", "Artist - Song"),
    ("Artist - Song (Lyrics)", "Artist - Song"),
    ("Artist - Song (with Lyrics)", "Artist - Song"),
    ("Artist - Song (Audio)", "Artist - Song"),
    ("Artist - Song (Official Video) [HD]", "Artist - Song"),
    ("Artist - Song (Official 4K Video)", "Artist - Song"),
    ("Artist - Song (Official Visualizer)", "Artist - Song"),
    ("Artist - Song (Offizielles Musikvideo)", "Artist - Song"),
    ("Artista - Canción (Video Oficial)", "Artista - Canción"),
    ("Artiste - Chanson (Clip Officiel)", "Artiste - Chanson"),
    ("[MV] IU - eight", "IU - eight"),
    ("IU - eight (M/V)", "IU - eight"),
    ("Artist - Song 【Official Video】", "Artist - Song"),
    ("Artist - Song (OFFICIAL VIDEO)", "Artist - Song"),
    # Beiwerk mitten im Titel: der Rest rückt zusammen
    ("LSD - Audio (Official Video) ft. Sia, Diplo, Labrinth", "LSD - Audio ft. Sia, Diplo, Labrinth"),
    # Segmente hinter " | "
    ("DARA - Bangaranga | Official", "DARA - Bangaranga"),
    ("Artist - Song | Official Video | Live", "Artist - Song | Live"),
    ("Artist - Song | Lyrics", "Artist - Song"),
    # Schwanz ohne Klammern (nur mit "official")
    ("Artist - Song Official Video", "Artist - Song"),
    ("Artist - Song - Official Music Video", "Artist - Song"),
    ("Artista - Canción Video Oficial", "Artista - Canción"),
    ("Artist - Get High Official Video", "Artist - Get High"),
    ("LSD - Audio Official Video", "LSD - Audio"),
])
def test_noise_is_removed(raw, expected):
    assert clean_title(raw) == expected


@pytest.mark.parametrize("title", [
    "Artist - Song",
    "Artist - Song (Live)",
    "Artist - Song (Remix)",
    "Artist - Song (feat. Someone)",
    "Artist - Song (Remastered 2009)",
    "Artist - Song (Official Live Video)",      # gemischt → bleibt ganz
    "Africa (Toto Cover) - Alex Melton",
    "The Buggles - Video Killed the Radio Star",
    "LSD - Audio",                              # Songtitel, kein Beiwerk
    "Charli XCX - Official",
    "El Alfa - 4K",
    "Artist - Song HD",                         # ohne Klammer und ohne "official" kein Eingriff
    "Il Valzer 💗 🍂 | Musica Folk | Organetto",
    "Magic Boleros - Bésame Mucho 🔥 | [Unplugged]",
    "Song_mit|Zeichen",
])
def test_real_title_parts_stay(title):
    assert clean_title(title) == title


def test_idempotent():
    once = clean_title("Artist - Song (Official Video) | Official Audio [HD]")
    assert once == "Artist - Song"
    assert clean_title(once) == once


@pytest.mark.parametrize("title", ["(Official Video)", "[HD]", "Official Video"])
def test_noise_only_title_is_kept(title):
    """Bliebe nichts übrig, lieber der Roh-Titel als ein leerer."""
    assert clean_title(title) == title


@pytest.mark.parametrize("title", ["", None])
def test_empty_passes_through(title):
    assert clean_title(title) == title


def test_variant_keywords_survive_for_autoplay():
    """Autoplay erkennt Varianten am Titel des laufenden Songs – die
    Schlagwörter dürfen beim Bereinigen nicht verloren gehen."""
    for raw in ("Song (Live) (Official Video)", "Song (Sped Up) [Official Audio]", "Song - Acoustic (Lyrics)"):
        assert has_variant_keyword(clean_title(raw))
