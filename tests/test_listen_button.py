"""Zuhören-Knopf (Karte und !listen-Nachricht): zeigt er, was wirklich gilt?"""
import asyncio
import types

import discord
import pytest

import config
from cogs.voice_listen import VoiceListen
from tests.conftest import FakeCtx, FakeVoiceClient, build_cog
from utils import voice
from utils.i18n import t
from views.listen_view import ListenView
from views.music_controls import MusicControlView

GREEN, GREY = discord.ButtonStyle.success, discord.ButtonStyle.secondary
BOT_ID = 9


class Message:
    def __init__(self, msg_id=1):
        self.id = msg_id
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


class Channel:
    name = "bot-commands"

    def __init__(self):
        self.sent = []

    async def send(self, text=None, **kwargs):
        self.sent.append(text)
        return Message(77)


class Interaction:
    def __init__(self, message, channel):
        self.message, self.channel = message, channel
        self.user = types.SimpleNamespace(id=1, voice=None, roles=[])
        self.log = []   # Reihenfolge der Antworten
        self.response = types.SimpleNamespace(
            is_done=lambda: bool(self.log), defer=self._defer,
            edit_message=self._edit, send_message=self._send)
        self.client = types.SimpleNamespace(is_owner=self._no)

    async def _no(self, _user):
        return False

    async def _defer(self):
        self.log.append("defer")

    async def _edit(self, **kwargs):
        self.log.append("edit")

    async def _send(self, text, **kwargs):
        self.log.append(text)


@pytest.fixture
def setup(monkeypatch):
    """VoiceListen + Musik-Cog + aktive Karte; das Modell-Laden ist ersetzt."""
    monkeypatch.setattr(config, "VOICE_CONTROL", True)
    monkeypatch.setattr(config, "VOICE_OWN_LISTEN", True)
    monkeypatch.setattr(config, "DM_BOT_USER_ID", 0)
    monkeypatch.setattr(config, "ADMIN_ROLE_ID", 0)
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", False)

    music = build_cog()
    music.is_radio = False
    vc = FakeVoiceClient()
    vc.listen = lambda sink: None
    vc.channel = types.SimpleNamespace(members=[])
    bot = types.SimpleNamespace(voice_clients=[vc], dm_speaking=False, user=types.SimpleNamespace(id=BOT_ID))
    listen = VoiceListen(bot)
    bot.get_cog = {"MusicCommands": music, "VoiceListen": listen}.get
    music.bot = bot
    listen.starts = True

    async def start():
        listen._own_listening = listen.starts
        return listen.starts

    listen._start_own_listening = start
    view = MusicControlView(music, FakeCtx(voice_client=vc), heading="### 🎵 Läuft", details="x")
    music.now_playing_msg, music.now_playing_view = Message(1), view
    return types.SimpleNamespace(listen=listen, music=music, view=view, bot=bot, channel=Channel())


def click(env, message=None):
    interaction = Interaction(message or env.music.now_playing_msg, env.channel)
    asyncio.run(env.view.listen.callback(interaction))
    return interaction


def test_knopf_steht_allein_unter_der_steuerreihe(setup):
    rows = setup.view.to_components()[0]["components"][-2:]
    assert [[b["custom_id"].rsplit(":", 1)[1] for b in r["components"]] for r in rows] == [
        ["back", "pause", "skip", "autoplay", "loop"], ["listen"]]


def test_ohne_voice_control_kein_knopf(setup, monkeypatch):
    monkeypatch.setattr(config, "VOICE_CONTROL", False)
    view = MusicControlView(setup.music, FakeCtx(voice_client=FakeVoiceClient()), heading="x")
    assert view.listen is None and view.sync_state() is False


def test_klick_schaltet_ein_und_wieder_aus(setup):
    interaction = click(setup)
    assert interaction.log[0] == "edit", "der Klick muss vor dem Modell-Laden beantwortet sein"
    assert setup.listen.enabled and setup.view.listen.style == GREEN
    assert setup.listen._ref_message is interaction.message
    assert setup.channel.sent == [], "der grüne Knopf ist Rückmeldung genug"

    click(setup)
    assert not setup.listen.enabled and setup.view.listen.style == GREY


def test_modell_nicht_ladbar_knopf_wird_wieder_grau(setup):
    setup.listen.starts = False
    click(setup)
    assert not setup.listen.enabled and setup.view.listen.style == GREY
    assert setup.channel.sent == [], "kein „Ich höre jetzt zu“, wenn es nicht stimmt"


def test_ohne_voice_channel_sagt_der_knopf_warum(setup):
    setup.bot.voice_clients = []
    assert click(setup).log == [t("error.no_voice_connected")]
    assert not setup.listen.enabled


def test_karte_nach_queue_ende_zeigt_den_zustand_weiter(setup):
    ended = setup.music.now_playing_msg
    setup.music._ended_np, setup.music.now_playing_msg = (ended, "Titel"), None
    assert click(setup, ended).log[0] == "edit"
    assert setup.view.listen.style == GREEN


def test_veralteter_knopf_tut_was_er_anzeigt(setup):
    """Karte noch grau, inzwischen per !listen on eingeschaltet: der Klick auf
    Grau heißt „an“ und darf nicht ausschalten."""
    setup.listen.enabled = True
    click(setup)
    assert setup.listen.enabled and setup.view.listen.style == GREEN


def test_listen_nachricht_schaltet_auch_die_karte_um(setup):
    view = ListenView(setup.listen)
    interaction = Interaction(Message(50), setup.channel)
    asyncio.run(view.children[0].callback(interaction))
    assert interaction.log[0] == "edit" and setup.listen.enabled
    assert setup.view.listen.style == GREEN and setup.music.now_playing_msg.edits
    assert ListenView(setup.listen).children[0].custom_id == "voicelisten:off"


@pytest.mark.parametrize("intended, still_on", [(None, False), (123, True)])
def test_verlassen_schaltet_aus_reparatur_nicht(setup, monkeypatch, intended, still_on):
    """Nach !l hört niemand mehr zu; die Voice-Reparatur hängt selbst wieder an."""
    monkeypatch.setattr(voice, "_intended", {5: intended} if intended else {})
    listen = setup.listen
    listen.enabled = listen._own_listening = True
    before = types.SimpleNamespace(channel=types.SimpleNamespace(guild=types.SimpleNamespace(id=5)))
    after = types.SimpleNamespace(channel=None)
    asyncio.run(listen.on_voice_state_update(types.SimpleNamespace(id=BOT_ID), before, after))
    assert (listen.enabled, listen._own_listening) == (still_on, still_on)


def join(env):
    env.bot.voice_clients[0].is_connected = lambda: True
    asyncio.run(env.listen.on_voice_state_update(
        types.SimpleNamespace(id=BOT_ID), types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=object())))


def command(env):
    ctx = types.SimpleNamespace(message=Message(5), channel=env.channel)
    asyncio.run(env.listen.on_command(ctx))
    return ctx.message


def test_beim_betreten_hoert_er_von_selbst_zu(setup, monkeypatch):
    monkeypatch.setattr(config, "VOICE_AUTO_LISTEN", True)
    message = command(setup)
    join(setup)
    assert setup.listen.enabled and setup.listen._ref_message is message
    assert setup.channel.sent == []


def test_ohne_befehl_beigetreten_hoert_ab_dem_ersten_befehl_zu(setup, monkeypatch):
    """AUTO_JOIN_OWNER: nach dem Beitritt kommt kein zweites Betreten, das einschalten könnte."""
    monkeypatch.setattr(config, "VOICE_AUTO_LISTEN", True)
    join(setup)
    assert not setup.listen.enabled
    message = command(setup)
    assert setup.listen.enabled and setup.listen._ref_message is message


def test_getipptes_listen_on_wird_beantwortet(setup):
    ctx = types.SimpleNamespace(bot=setup.bot, author=types.SimpleNamespace(roles=[]),
                                message=Message(5), channel=setup.channel, send=setup.channel.send)
    asyncio.run(VoiceListen.listen_cmd.callback(setup.listen, ctx, "on"))
    assert setup.channel.sent == [t("status.listen_on", wake=config.VOICE_WAKE_WORDS[0])]


def test_von_hand_ausgeschaltet_bleibt_aus(setup, monkeypatch):
    monkeypatch.setattr(config, "VOICE_AUTO_LISTEN", True)
    command(setup)
    join(setup)
    click(setup)   # Knopf ist grün → aus
    join(setup)
    assert not setup.listen.enabled


@pytest.mark.parametrize("flag, with_command", [(False, True), (True, False)])
def test_kein_auto_ohne_flag_oder_textkanal(setup, monkeypatch, flag, with_command):
    """Ohne vorherigen Befehl fehlt die Referenz: er hörte zu, könnte aber nichts ausführen."""
    monkeypatch.setattr(config, "VOICE_AUTO_LISTEN", flag)
    if with_command:
        command(setup)
    join(setup)
    assert not setup.listen.enabled


def test_ausschalten_waehrend_das_modell_laedt(setup, monkeypatch):
    """Sonst finge der Bot nach dem Laden doch noch an zuzuhören."""
    listen = setup.listen
    del listen._start_own_listening   # die echte Methode
    listen._reply_channel = setup.channel
    monkeypatch.setattr("cogs.voice_listen.voice_client_cls", lambda: object)

    def load(*_args):
        listen.enabled = False
        return object(), "test"

    monkeypatch.setattr("cogs.voice_listen.stt.load_model", load)
    listen.enabled = True
    assert asyncio.run(listen._start_own_listening()) is False
    assert not listen._own_listening and listen._model is None and not listen._loading
