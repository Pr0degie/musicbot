"""play_counts.json wird tolerant geladen.

_record_play läuft bei jedem Songstart (vor vc.play()). Früher übernahm
__init__ jedes gültige JSON ungeprüft – eine Datei mit `[]`, `null` oder einem
kaputten Eintrag ließ danach jeden Track im Fehlerpfad von play_next enden.
"""

import json

import pytest

from cogs.music import MusicCommands, load_play_counts

URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
GOOD = {URL: {"title": "Song A", "count": 3}}


def _write(tmp_path, content) -> object:
    path = tmp_path / "play_counts.json"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def test_fehlende_datei_ergibt_leere_zaehler(tmp_path):
    assert load_play_counts(tmp_path / "gibt-es-nicht.json") == {}


def test_gueltige_datei_wird_unveraendert_geladen(tmp_path):
    assert load_play_counts(_write(tmp_path, json.dumps(GOOD))) == GOOD


@pytest.mark.parametrize("inhalt", ["{kaputt", "", "[]", "null", "42", '"text"', b"\xff\xfe\x00kein utf-8"])
def test_unbrauchbare_datei_ergibt_leere_zaehler(tmp_path, inhalt):
    assert load_play_counts(_write(tmp_path, inhalt)) == {}


def test_unbrauchbare_eintraege_werden_ignoriert_der_rest_bleibt(tmp_path):
    data = {
        **GOOD,
        "https://a.example/1": 5,                               # altes/fremdes Format
        "https://a.example/2": {"title": "ohne count"},
        "https://a.example/3": {"title": None, "count": 1},
        "https://a.example/4": {"title": "x", "count": "3"},
        "https://a.example/5": {"title": "x", "count": True},
    }
    assert load_play_counts(_write(tmp_path, json.dumps(data))) == GOOD


def test_default_pfad_ist_score_file(tmp_path, monkeypatch):
    path = _write(tmp_path, json.dumps(GOOD))
    monkeypatch.setattr("cogs.music.SCORE_FILE", path)
    assert load_play_counts() == GOOD


def test_record_play_zaehlt_auf_geladenen_zaehlern_weiter(tmp_path):
    """Die geladene Form ist genau die, mit der _record_play arbeitet."""
    mc = MusicCommands.__new__(MusicCommands)
    mc._play_counts = load_play_counts(_write(tmp_path, json.dumps(GOOD)))
    MusicCommands._record_play(mc, URL, "Song A (neu)")
    MusicCommands._record_play(mc, "https://b.example", "Song B")
    assert mc._play_counts == {
        URL: {"title": "Song A (neu)", "count": 4},
        "https://b.example": {"title": "Song B", "count": 1},
    }
