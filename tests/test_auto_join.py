"""utils/auto_join.py – nach dem Start zum Owner, ohne den Start je aufzuhalten."""
import asyncio
import types

import utils.auto_join as auto_join
from utils.auto_join import join_owner

OWNER_ID = 1


def member(user_id, bot=False):
    return types.SimpleNamespace(id=user_id, bot=bot)


def make_bot(*channels, voice_client=None):
    """Bot mit einem leeren Server und einem, der die Channels (Mitgliederlisten) enthält."""
    guild = types.SimpleNamespace(voice_client=voice_client)
    guild.voice_channels = [types.SimpleNamespace(name=f"c{i}", members=list(m), guild=guild)
                            for i, m in enumerate(channels)]

    async def is_owner(user):
        return user.id == OWNER_ID

    return types.SimpleNamespace(
        guilds=[types.SimpleNamespace(voice_channels=[], voice_client=None), guild], is_owner=is_owner)


def run(bot, monkeypatch, error=None):
    joined = []

    async def connect(channel):
        if error:
            raise error
        joined.append(channel.name)

    monkeypatch.setattr(auto_join, "connect_voice", connect)
    return asyncio.run(join_owner(bot)), joined


def test_geht_in_den_channel_des_owners(monkeypatch):
    bot = make_bot([member(2)], [member(3, bot=True), member(OWNER_ID)])
    assert run(bot, monkeypatch) == (True, ["c1"])


def test_owner_in_keinem_channel_bleibt_draussen(monkeypatch):
    assert run(make_bot([member(2)], []), monkeypatch) == (False, [])


def test_schon_verbunden_verbindet_nicht_noch_einmal(monkeypatch):
    bot = make_bot([member(OWNER_ID)], voice_client=object())
    assert run(bot, monkeypatch) == (False, [])


def test_gescheiterter_beitritt_wirft_nicht(monkeypatch):
    bot = make_bot([member(OWNER_ID)])
    assert run(bot, monkeypatch, error=asyncio.TimeoutError()) == (False, [])
