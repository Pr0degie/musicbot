"""YouTube-Links für !p: nackter Link im Bot-Channel (LINK_CHANNEL_ID, main.py → on_message)
und Mix-Links (cogs/music.py)."""
import re

# Nur ein Link und sonst nichts; <…> ist Discords Schreibweise ohne Vorschau.
_VIDEO_LINK = re.compile(
    r"<?https?://"
    r"(?:(?:www\.|m\.|music\.)?youtube\.com/(?:watch\?(?:[^\s>]*&)?v=|shorts/|live/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])[^\s>]*>?",
    re.IGNORECASE,
)


# Mix = endlose, von YouTube erzeugte Liste (RD…). RDCLAK… sind dagegen feste
# Playlists von YouTube Music und bleiben Playlists.
_MIX = re.compile(r"[?&]list=RD(?!CLAK)", re.IGNORECASE)


def without_mix(url):
    """Mix-Link → nur das Video daraus; alles andere unverändert.

    Einen Mix liest yt_dlp Seite für Seite (gemessen: über 2000 Einträge, 30 s)
    und läuft in den Timeout, obwohl ein einzelner Song gemeint war."""
    return (bare_youtube_link(url) if _MIX.search(url) else None) or url


def bare_youtube_link(content):
    """Video-URL, wenn die Nachricht nur aus einem YouTube-Video-Link besteht, sonst None.

    Zurück kommt immer die schlichte watch-URL: YouTube hängt beim Kopieren gern
    `&list=RD…` an (Mix) – damit würde !p die ganze Liste einreihen statt des Songs.
    Reine Playlist- und Kanal-Links zählen nicht, die gibt es weiter über !p.
    """
    m = _VIDEO_LINK.fullmatch((content or "").strip())
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else None
