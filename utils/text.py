"""Abhängigkeitsfreie Text-Helfer (keine yt_dlp/discord-Importe → überall testbar)."""

import re

_BRACKET_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_FEAT_RE = re.compile(r"\s*(?:feat\.?|ft\.?|featuring)\s+\S.*", re.IGNORECASE)

# Varianten-Schlagwörter (Cover, Live, Remix, Sped-up, …): markieren einen
# Kandidaten als Variante eines Songs. Immer auf dem ROH-Titel prüfen – die
# Schlagwörter stehen oft in Klammern, die normalize_title wegstrippt.
_VARIANT_RE = re.compile(
    r"\b(cover|live|remix|sped[\s-]*up|nightcore|slowed|reverb|acoustic|instrumental|karaoke|8d)\b",
    re.IGNORECASE,
)


def normalize_title(title: str) -> str:
    """Normalisiert einen Song-Titel für Duplikat-Erkennung.

    YouTube-Titel folgen oft dem Muster "Artist - Song | Context | Context".
    Wir nehmen bevorzugt das Segment mit ' - ' (Artist-Trenner), damit
    'Winner's Performance | DARA - Bangaranga (Reprise) | ...' und
    'DARA - Bangaranga | ...' beide auf 'bangaranga dara' reduziert werden.
    Hat kein Segment ein ' - ', wird der GANZE Titel normalisiert – der
    frühere Fallback auf segments[0] erzeugte Mini-Wortmengen, gegen die
    kein Duplikat-Check mehr matchen konnte.
    """
    segments = title.split(" | ")
    core = next((s for s in segments if " - " in s), title)
    t = _BRACKET_RE.sub("", core)
    t = _FEAT_RE.sub("", t)
    t = re.sub(r"[^\w\s]", " ", t)
    words = re.sub(r"\s+", " ", t).strip().lower().split()
    return " ".join(sorted(words))


# --- Anzeige-Titel: Beiwerk wie "(Official Video)" entfernen -----------------
# Starke Wörter machen einen Zusatz zu Beiwerk, Füllwörter dürfen nur daneben
# stehen ("(Official Music Video)", "(with Lyrics)"). Varianten-Schlagwörter
# (Live, Remix, Cover, …) stehen bewusst in keiner Menge – sie gehören zum Titel.
_OFFICIAL_PRE = frozenset({"official", "offizielles", "offizielle", "offizieller"})
# Nachgestellt: "Video Oficial", "Clip Officiel", "Video Ufficiale".
_OFFICIAL_POST = frozenset({"oficial", "officiel", "officielle", "ufficiale"})
_OFFICIAL = _OFFICIAL_PRE | _OFFICIAL_POST
_NOISE_STRONG = _OFFICIAL | frozenset({
    "video", "vídeo", "videoclip", "musikvideo", "audio", "lyric", "lyrics", "letra",
    "visualizer", "visualiser", "mv", "hd", "hq", "uhd", "4k", "8k", "1080p", "720p",
})
_NOISE_FILLER = frozenset({"the", "with", "and", "con", "music", "musik", "clip", "full", "high", "quality"})
_NOISE = _NOISE_STRONG | _NOISE_FILLER
_WORD_RE = re.compile(r"[^\W_]+")
_NOISE_BRACKET_RE = re.compile(r"[\(\[【]([^\(\)\[\]【】]*)[\)\]】]")
_PIPE_SPLIT_RE = re.compile(r"\s+\|\s+")
_TRAILING_SEP_RE = re.compile(r"[\s\-–—|:·•]+$")


def _is_noise(text: str) -> bool:
    """True, wenn der Text nur aus Beiwerk-Wörtern besteht (mindestens ein starkes)."""
    words = _WORD_RE.findall(text.lower().replace("m/v", "mv"))
    return bool(words) and all(w in _NOISE for w in words) and any(w in _NOISE_STRONG for w in words)


def clean_title(title: str) -> str:
    """Titel ohne YouTube-Beiwerk – für alles, was der Bot anzeigt und speichert.

    Entfernt werden
    - Klammern, die nur Beiwerk enthalten: "(Official Video)", "[Official Music
      Video]", "(Lyrics)", "(Audio)", "[HD]", "(Video Oficial)", "【MV】";
    - reine Beiwerk-Segmente hinter " | ": "Song | Official", "Song | Lyrics";
    - ein Beiwerk-Schwanz ohne Klammern, sofern "official" darin steht:
      "Artist - Song Official Video", "Artist - Song - Official Audio".
    Alles andere bleibt: "(Live)", "(Remix)", "(feat. X)", "(Remastered 2009)"
    und gemischte Klammern wie "(Official Live Video)". Ohne Klammer reicht ein
    einzelnes Wort nie – Songs heißen auch "Audio" oder "Official".
    Idempotent; bliebe nichts übrig, kommt der Titel unverändert zurück."""
    if not title:
        return title
    t = _NOISE_BRACKET_RE.sub(lambda m: "" if _is_noise(m.group(1)) else m.group(0), title)
    first, *rest = _PIPE_SPLIT_RE.split(t)
    t = " | ".join([first] + [seg for seg in rest if not _is_noise(seg)])

    # Schwanz ohne Klammern: Lauf von Beiwerk-Wörtern am Ende, geschnitten wird
    # ab dem ersten "official" (bzw. ab dem Wort davor bei "Video Oficial").
    words = list(_WORD_RE.finditer(t))
    start = len(words)
    while start > 0 and words[start - 1].group().lower() in _NOISE:
        start -= 1
    cut = next((i for i in range(start, len(words)) if words[i].group().lower() in _OFFICIAL), None)
    if cut is not None:
        if words[cut].group().lower() in _OFFICIAL_POST and cut > start:
            cut -= 1
        if len(words) - cut >= 2 and cut > 0:
            t = t[:words[cut].start()]

    t = _TRAILING_SEP_RE.sub("", " ".join(t.split()))
    return t or title.strip()


def has_variant_keyword(title: str) -> bool:
    """True, wenn der Roh-Titel ein Varianten-Schlagwort enthält
    (Cover/Live/Remix/Sped-up/Nightcore/…) – auch in Klammern."""
    return bool(_VARIANT_RE.search(title or ""))


def title_core_words(title: str) -> set:
    """Kern-Wortmenge für den Varianten-Vergleich: Klammer-Inhalte bleiben
    erhalten (dort steht oft der Original-Künstler: 'Africa (Toto Cover) -
    Alex Melton' behält 'toto'), die Varianten-Schlagwörter selbst fliegen raus."""
    t = _VARIANT_RE.sub(" ", title or "")
    t = _FEAT_RE.sub("", t)
    t = re.sub(r"[^\w\s]", " ", t)
    return set(re.sub(r"\s+", " ", t).strip().lower().split())


def parse_time(s: str):
    """Parst '1:23' → 83 oder '83' → 83. Gibt None bei ungültiger Eingabe zurück."""
    s = s.strip()
    if ":" in s:
        parts = s.split(":", 1)
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            return None
    try:
        return int(s)
    except ValueError:
        return None


def progress_bar(elapsed, total, length=21):
    """'▬▬▬🔘▬▬▬▬ m:ss / m:ss' – None wenn Dauer unbekannt."""
    if not total or total <= 0:
        return None
    # elapsed auch fürs Zeitlabel clampen – sonst läuft die Anzeige über die
    # Songdauer hinaus und der Bar-String ändert sich endlos weiter (jeder
    # Tick ein neuer String → die _np_last_desc-Dedupe greift nie).
    elapsed = min(max(0.0, elapsed), total)
    frac = elapsed / total
    pos = int(frac * (length - 1))
    bar = "▬" * pos + "🔘" + "▬" * (length - 1 - pos)
    fmt = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
    return f"{bar} {fmt(elapsed)} / {fmt(total)}"


# Emojis im Link-Text: Discord stellt den Markdown-Link [Text](<url>) dann gar
# nicht dar, sondern zeigt ihn als Rohtext (live getestet 22.11.2026: derselbe
# Titel ohne Emojis wird Link, mit – auch kurz – nicht). Erfasst Piktogramme,
# Flaggen, Hauttöne, Variation Selector, ZWJ und Keycap.
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U0001FC00-\U0001FFFF☀-➿⬀-⯿"
    "⌀-⏿︎️‍⃣\U000E0020-\U000E007F]"
)
# Klammern zerreißen die Link-Syntax; Backslash-Escapes (\| \[) vermeiden wir
# vorsorglich ganz und ersetzen kritische Zeichen durch harmlose Lookalikes.
_LINK_LABEL_MAP = str.maketrans({"[": "(", "]": ")", "\\": "/", "`": "'", "*": "∗"})


def link_label(text: str) -> str:
    r"""Titel als Text eines Discord-Markdown-Links: ohne Emojis, ohne Backslash-Escapes.

    Emojis fliegen raus (sonst kein Link), Klammern werden zu runden Klammern,
    ``*``/`` ` ``/``\`` zu harmlosen Lookalikes. Doppelte ``|``/``_``/``~``
    (Spoiler, Unterstrich, Durchstreichen) werden mit einem Leerzeichen
    aufgebrochen; einzelne bleiben – „Song | Künstler" sieht unverändert aus.
    Leerer String, wenn nichts übrig bleibt (Titel nur aus Emojis)."""
    label = _EMOJI.sub("", text or "").translate(_LINK_LABEL_MAP)
    for pair in ("||", "__", "~~"):
        while pair in label:
            label = label.replace(pair, f"{pair[0]} {pair[1]}")
    return " ".join(label.split())
