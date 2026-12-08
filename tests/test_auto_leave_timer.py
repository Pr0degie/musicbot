"""Auto-Leave: der Timer startet, wenn der letzte Mensch den Channel verlässt,
und läuft dann durch.

on_voice_state_update feuert für jede Voice-Änderung auf dem Server – auch für
Mute/Deafen oder Wechsel in anderen Channels. Früher brach jedes dieser Events
den laufenden Timer ab und startete ihn neu: auf einem belebten Server verließ
der Bot einen leeren Channel nie.
"""

import asyncio
import types

from conftest import build_cog


class _Member:
    def __init__(self, bot=False):
        self.bot = bot
        self.guild = None


def _guild_with(vc_members):
    channel = types.SimpleNamespace(members=vc_members)
    vc = types.SimpleNamespace(channel=channel)
    return types.SimpleNamespace(voice_client=vc), vc


def _cog():
    mc = build_cog()
    started = []

    async def auto_leave(voice_client):
        started.append(voice_client)
        await asyncio.sleep(3600)

    mc._auto_leave = auto_leave
    return mc, started


def test_weitere_events_bei_leerem_channel_starten_den_timer_nicht_neu():
    async def run():
        mc, started = _cog()
        guild, vc = _guild_with([_Member(bot=True)])       # nur noch der Bot selbst
        fremder = _Member()
        fremder.guild = guild

        await mc.on_voice_state_update(fremder, None, None)
        first = mc.auto_leave_task
        assert first is not None
        await asyncio.sleep(0)

        # Jemand mutet sich in einem anderen Channel, wechselt, streamt …
        for _ in range(3):
            await mc.on_voice_state_update(fremder, None, None)
        await asyncio.sleep(0)

        assert mc.auto_leave_task is first, "der laufende Timer bleibt derselbe"
        assert not first.cancelled() and not first.done()
        assert started == [vc], "genau ein Timer wurde gestartet"
        first.cancel()

    asyncio.run(run())


def test_rueckkehr_bricht_den_timer_ab_und_erneutes_verlassen_startet_ihn_neu():
    async def run():
        mc, started = _cog()
        mensch = _Member()
        members = [_Member(bot=True)]
        guild, vc = _guild_with(members)
        mensch.guild = guild

        await mc.on_voice_state_update(mensch, None, None)      # Channel leer
        first = mc.auto_leave_task
        await asyncio.sleep(0)

        members.append(mensch)                                   # kommt zurück
        await mc.on_voice_state_update(mensch, None, None)
        await asyncio.sleep(0)
        assert first.cancelled() and mc.auto_leave_task is None

        members.remove(mensch)                                   # geht wieder
        await mc.on_voice_state_update(mensch, None, None)
        second = mc.auto_leave_task
        assert second is not None and second is not first
        second.cancel()

    asyncio.run(run())


def test_timer_eines_frueheren_voice_clients_wird_ersetzt():
    """Nach einem Neuaufbau der Sprachverbindung gibt es einen neuen
    Voice-Client – der Timer des alten prüft nur noch den toten Client."""
    async def run():
        mc, started = _cog()
        guild, old_vc = _guild_with([_Member(bot=True)])
        fremder = _Member()
        fremder.guild = guild
        await mc.on_voice_state_update(fremder, None, None)
        first = mc.auto_leave_task
        await asyncio.sleep(0)

        new_vc = types.SimpleNamespace(channel=old_vc.channel)
        guild.voice_client = new_vc
        await mc.on_voice_state_update(fremder, None, None)
        await asyncio.sleep(0)

        assert first.cancelled()
        assert mc.auto_leave_task is not first and started == [old_vc, new_vc]
        mc.auto_leave_task.cancel()

    asyncio.run(run())


def test_abgelaufener_timer_wird_ersetzt():
    async def run():
        mc, started = _cog()
        guild, vc = _guild_with([_Member(bot=True)])
        fremder = _Member()
        fremder.guild = guild

        async def done():
            return None

        mc.auto_leave_task = asyncio.create_task(done())
        await asyncio.sleep(0)
        assert mc.auto_leave_task.done()

        await mc.on_voice_state_update(fremder, None, None)
        assert not mc.auto_leave_task.done()
        mc.auto_leave_task.cancel()

    asyncio.run(run())


def test_bots_und_fehlender_voice_client_loesen_nichts_aus():
    async def run():
        mc, started = _cog()
        guild, vc = _guild_with([_Member(bot=True)])
        bot_member = _Member(bot=True)
        bot_member.guild = guild
        await mc.on_voice_state_update(bot_member, None, None)
        assert mc.auto_leave_task is None

        mensch = _Member()
        mensch.guild = types.SimpleNamespace(voice_client=None)
        await mc.on_voice_state_update(mensch, None, None)
        assert mc.auto_leave_task is None

    asyncio.run(run())
