"""utils/online_notice.py – „bin online“ nach dem Start darf den Start nie aufhalten."""
import asyncio

import discord

import utils.online_notice as notice
from utils.i18n import t
from utils.online_notice import announce_online, online_text


class FakeChannel:
    name = "bot-commands"

    def __init__(self, error=None):
        self.sent = []
        self._error = error

    async def send(self, text, silent=False):
        if self._error:
            raise self._error
        assert silent is True, "Online-Nachricht pingt niemanden an"
        self.sent.append(text)


class FakeBot:
    def __init__(self, cached=None, fetched=None):
        self._cached, self._fetched = cached, fetched

    def get_channel(self, channel_id):
        return self._cached

    async def fetch_channel(self, channel_id):
        if self._fetched is None:
            raise discord.DiscordException("Unknown Channel")
        return self._fetched


def _ohne_sprueche(monkeypatch, tmp_path):
    monkeypatch.setattr(notice, "MESSAGES_FILE", tmp_path / "gibts-nicht.txt")


def test_sendet_in_den_kanal_aus_dem_cache(monkeypatch, tmp_path):
    _ohne_sprueche(monkeypatch, tmp_path)
    channel = FakeChannel()
    assert asyncio.run(announce_online(FakeBot(cached=channel), 1)) is True
    assert channel.sent == [t("status.online")]


def test_kanal_nicht_im_cache_wird_nachgeladen(monkeypatch, tmp_path):
    _ohne_sprueche(monkeypatch, tmp_path)
    channel = FakeChannel()
    assert asyncio.run(announce_online(FakeBot(fetched=channel), 1)) is True
    assert channel.sent == [t("status.online")]


def test_unbekannter_kanal_oder_fehlende_rechte_werfen_nicht(monkeypatch, tmp_path):
    _ohne_sprueche(monkeypatch, tmp_path)
    assert asyncio.run(announce_online(FakeBot(), 1)) is False
    verboten = FakeChannel(error=discord.DiscordException("Missing Permissions"))
    assert asyncio.run(announce_online(FakeBot(cached=verboten), 1)) is False
    assert verboten.sent == []


def test_spruch_kommt_aus_der_datei(monkeypatch, tmp_path):
    datei = tmp_path / "online_messages.txt"
    # BOM, Kommentar und Leerzeilen wie aus dem Windows-Editor.
    datei.write_text("﻿# meine Sprüche\n\n  Erster Spruch  \nZweiter {Spruch} | [x]\n\n", encoding="utf-8")
    assert {online_text(datei) for _ in range(60)} == {"Erster Spruch", "Zweiter {Spruch} | [x]"}
    monkeypatch.setattr(notice, "MESSAGES_FILE", datei)
    channel = FakeChannel()
    assert asyncio.run(announce_online(FakeBot(cached=channel), 1)) is True
    assert channel.sent[0] in {"Erster Spruch", "Zweiter {Spruch} | [x]"}


def test_leere_datei_faellt_auf_den_standardtext_zurueck(tmp_path):
    datei = tmp_path / "online_messages.txt"
    datei.write_text("# nur ein Kommentar\n\n", encoding="utf-8")
    assert online_text(datei) == t("status.online")
