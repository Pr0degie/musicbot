"""Whisper gibt auf unklarem Ton seinen Hinweistext zurück – daraus darf nie ein
Befehl werden (am 31.12.2026 startete so zweimal ein Song)."""
import pytest

from cogs.voice_listen import STT_PROMPT
from utils.nl_parser import build_wake_re, parse_utterance
from utils.stt import ist_prompt_echo

ALTER_HINWEIS = "Ananas, spiel mal ein Lied."


@pytest.mark.parametrize("text", [
    # beide wörtlich aus dem bot.log
    "Ananas, spiel mal ein Lied. Ananas, spiel mal ein Lied. Ananas, spiel mal ein Lied.",
    "Ananas spiel mal ein Lied.",
])
def test_echo_trotz_wiederholung_und_satzzeichen_erkannt(text):
    assert ist_prompt_echo(text, ALTER_HINWEIS)


@pytest.mark.parametrize("text", [
    "", "...", "Ananas, spiel mal Bohemian Rhapsody.", "Ananas, skip.",
    "Hä, wann hab ich den Ananas gesagt?",
])
def test_echte_saetze_bleiben(text):
    assert not ist_prompt_echo(text, "Ananas.")


def test_hinweistext_ist_selbst_kein_befehl():
    import config
    _, intent = parse_utterance(STT_PROMPT, build_wake_re(config.VOICE_WAKE_WORDS))
    assert intent is None
    assert ist_prompt_echo(f"{STT_PROMPT} {STT_PROMPT}", STT_PROMPT)
