"""REQUIRE_SAME_VOICE an den Stellen, die der Check früher nicht erreichte:
!radio, !j, !l, !p/!next bei laufendem Radio und die Alternativ-Buttons der Suche.

Je Stelle dieselben vier Fälle: Flag an → von außerhalb abgelehnt, aus dem
Channel des Bots erlaubt, Owner immer durch; Flag aus → wie vorher (ADR 0004).
Die Flag-aus-Fälle laufen mit einem bot/client, dessen is_owner knallt: würde
irgendeine Prüfung laufen, fiele der Test.

Dazu der Weg über die Sprachsteuerung: VoiceListen.handle_text() durch die
echte Command-Pipeline von discord.py (get_context + invoke, mit Checks).
"""

import asyncio
import types

import discord
import pytest
from discord.ext import commands

import config
from cogs.basic import BasicCommands
from cogs.music import MusicCommands
from cogs.voice_listen import VoiceListen
from conftest import FakeCtx, FakeVoiceClient, build_cog, cleanup_cog, make_fake_source
from test_paused_player_discard import _write_station_file
from test_radio_commands_during_radio import RadioVoiceClient
from utils import checks
from utils import voice as uv
from utils.i18n import t
from utils.nl_parser import build_wake_re
from views.music_controls import SearchAutoplayView

DENIED = t("error.same_voice_required")
SONG_URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


def run(coro):
    return asyncio.run(coro)


# --- Fakes ------------------------------------------------------------------

GUILD = types.SimpleNamespace(id=4711)


class Channel:
    def __init__(self, cid, name):
        self.id = cid
        self.name = name
        self.guild = GUILD
        self.members = []
        self.connects = 0

    async def connect(self, **kwargs):
        self.connects += 1


class Member:
    def __init__(self, uid, channel=None, bot=False):
        self.id = uid
        self.bot = bot
        self.display_name = f"user{uid}"
        self.voice = types.SimpleNamespace(channel=channel) if channel else None
        if channel is not None:
            channel.members.append(self)


class BotVC:
    """Voice-Client des Bots für !j/!l: merkt sich Wechsel und Abgang."""

    def __init__(self, channel):
        self.channel = channel
        self.guild = GUILD
        self.moves = []
        self.disconnected = False

    async def move_to(self, channel):
        self.moves.append(channel.id)
        self.channel = channel

    async def disconnect(self, **kwargs):
        self.disconnected = True


OWNER_ID = 1


class OwnerBot:
    async def is_owner(self, user):
        return getattr(user, "id", None) == OWNER_ID


class BoomBot:
    """is_owner knallt – beweist, dass bei Flag aus gar keine Prüfung läuft."""

    async def is_owner(self, user):
        raise AssertionError("is_owner darf hier nicht aufgerufen werden")


class Ctx:
    def __init__(self, author, vc, bot):
        self.author = author
        self.voice_client = vc
        self.bot = bot
        self.sent = []

    async def send(self, text=None, **kwargs):
        self.sent.append(text)


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    """Ausgangslage jedes Tests: beide Flags aus, kein gemerkter Channel."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", False)
    monkeypatch.setattr(config, "MOVE_GUARD", False)
    yield
    uv.forget_intended_channel(GUILD.id)


def _scene(listeners=True):
    """Bot sitzt in „Bei“, dort hört (wenn listeners) jemand zu; „Drüben“ ist leer."""
    home, other = Channel(10, "Bei"), Channel(20, "Drüben")
    home.members.append(Member(999, bot=True))      # der Bot selbst zählt nie als Zuhörer
    if listeners:
        Member(50, home)
    return home, other, BotVC(home)


# ---------------------------------------------------------------------------
# Die Helfer
# ---------------------------------------------------------------------------

def test_check_flag_aus_fasst_den_ctx_nicht_an():
    # object() hat weder bot noch author: jeder Zugriff wäre ein AttributeError.
    assert run(checks.check_same_voice(object())) is True
    assert run(checks.check_same_voice_interaction(object(), object())) is True


def test_decorator_und_direkter_aufruf_sind_derselbe_check():
    assert checks.require_same_voice().predicate is checks.check_same_voice


def test_has_listeners_zaehlt_nur_menschen():
    home, _other, vc = _scene(listeners=False)
    assert checks.has_listeners(vc) is False
    Member(50, home)
    assert checks.has_listeners(vc) is True
    # Mitgliederliste nicht lesbar → im Zweifel schützen
    assert checks.has_listeners(types.SimpleNamespace(channel=object())) is True


# ---------------------------------------------------------------------------
# !l
# ---------------------------------------------------------------------------

def _leave(author, vc, bot):
    ctx = Ctx(author, vc, bot)
    run(BasicCommands.leave.callback(BasicCommands(bot), ctx))
    return ctx


def test_l_von_ausserhalb_wird_abgelehnt(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene()
    ctx = _leave(Member(2, other), vc, OwnerBot())
    assert ctx.sent == [DENIED] and not vc.disconnected


def test_l_ohne_eigenen_voice_channel_wird_abgelehnt(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, _other, vc = _scene()
    ctx = _leave(Member(2), vc, OwnerBot())
    assert ctx.sent == [DENIED] and not vc.disconnected


def test_l_von_ausserhalb_auch_wenn_der_bot_allein_ist(monkeypatch):
    """Bewusst streng wie !stop/!clear: den leeren Channel räumt das Auto-Leave."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene(listeners=False)
    ctx = _leave(Member(2, other), vc, OwnerBot())
    assert ctx.sent == [DENIED] and not vc.disconnected


def test_l_aus_dem_channel_des_bots_geht(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    home, _other, vc = _scene()
    # BoomBot: derselbe Channel muss VOR dem Owner-Check durchlassen.
    ctx = _leave(Member(2, home), vc, BoomBot())
    assert ctx.sent == [t("status.left")] and vc.disconnected


def test_l_vom_owner_geht_immer(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene()
    ctx = _leave(Member(OWNER_ID, other), vc, OwnerBot())
    assert ctx.sent == [t("status.left")] and vc.disconnected


def test_l_bot_nicht_im_voice_meldet_wie_bisher(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    ctx = _leave(Member(2), None, BoomBot())
    assert ctx.sent == [t("error.bot_not_in_voice")]


def test_l_flag_aus_unveraendert():
    _home, other, vc = _scene()
    ctx = _leave(Member(2, other), vc, BoomBot())
    assert ctx.sent == [t("status.left")] and vc.disconnected


# ---------------------------------------------------------------------------
# !j
# ---------------------------------------------------------------------------

def _join(author, vc, bot):
    ctx = Ctx(author, vc, bot)
    run(BasicCommands.join.callback(BasicCommands(bot), ctx))
    return ctx


def test_j_holt_den_bot_nicht_von_seinen_zuhoerern_weg(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    home, other, vc = _scene()
    ctx = _join(Member(2, other), vc, OwnerBot())
    assert ctx.sent == [DENIED]
    assert vc.moves == [] and vc.channel is home


def test_j_bot_allein_im_channel_darf_geholt_werden(monkeypatch):
    """Niemand hört zu → niemandem wird etwas weggenommen."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene(listeners=False)
    # BoomBot: ohne Zuhörer läuft gar keine Prüfung.
    ctx = _join(Member(2, other), vc, BoomBot())
    assert vc.moves == [other.id]
    assert ctx.sent == [t("status.moved_to", channel=other.name)]


def test_j_bot_nicht_im_voice_bleibt_frei(monkeypatch):
    """Kein „selber Channel“, den man verlangen könnte: Beitreten geht immer."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    other = Channel(20, "Drüben")
    ctx = _join(Member(2, other), None, BoomBot())
    assert other.connects == 1
    assert ctx.sent == [t("status.joined", channel=other.name)]


def test_j_aus_dem_channel_des_bots_ist_kein_wegholen(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    home, _other, vc = _scene()
    ctx = _join(Member(2, home), vc, BoomBot())
    assert ctx.sent == [t("status.moved_to", channel=home.name)] and vc.channel is home


def test_j_vom_owner_verschiebt_immer(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene()
    ctx = _join(Member(OWNER_ID, other), vc, OwnerBot())
    assert vc.moves == [other.id]
    assert ctx.sent == [t("status.moved_to", channel=other.name)]


def test_j_ohne_eigenen_voice_channel_meldet_wie_bisher(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, _other, vc = _scene()
    ctx = _join(Member(2), vc, BoomBot())
    assert ctx.sent == [t("error.no_voice")] and vc.moves == []


def test_j_flag_aus_unveraendert():
    _home, other, vc = _scene()
    ctx = _join(Member(2, other), vc, BoomBot())
    assert vc.moves == [other.id]
    assert ctx.sent == [t("status.moved_to", channel=other.name)]


def test_j_move_schutz_hat_vorrang(monkeypatch):
    """Beide Flags an: die Absage des Move-Schutzes bleibt, wie sie war."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    monkeypatch.setattr(config, "MOVE_GUARD", True)
    _home, other, vc = _scene()
    ctx = _join(Member(2, other), vc, OwnerBot())
    assert ctx.sent == [t("error.move_owner_only")] and vc.moves == []


# ---------------------------------------------------------------------------
# !radio, !p und !next bei laufendem Radio
# ---------------------------------------------------------------------------

class MusicCtx(FakeCtx):
    def __init__(self, vc, author, bot):
        super().__init__(vc)
        self.author = author
        self.bot = bot


async def _music(monkeypatch, tmp_path, *, song_playing=False):
    """Cog mit Voice-Client in „Bei“; play_next ist stillgelegt und zählt nur."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(discord, "FFmpegOpusAudio", make_fake_source())
    monkeypatch.setattr(config, "URL_VALIDATION", "off")
    _write_station_file()
    home, other = Channel(10, "Bei"), Channel(20, "Drüben")
    vc = RadioVoiceClient()
    vc.channel = home
    mc = build_cog()
    mc.dl.url_ydl = types.SimpleNamespace(
        extract_info=lambda query, download=False: {"webpage_url": query, "title": "Song"})
    started = []

    async def play_next(_ctx):
        started.append(list(mc.queue))

    async def reconnect(*args, **kwargs):
        pass

    mc.play_next = play_next
    mc._reconnect_radio = reconnect
    if song_playing:
        vc.play(object(), after=lambda error: None)
        mc.is_playing = True
        mc.current_track = (SONG_URL, "Läuft", 200)
    return mc, vc, home, other, started


async def _start_radio(mc, vc):
    insider = Member(77, vc.channel)
    await MusicCommands.radio_play.callback(mc, MusicCtx(vc, insider, BoomBot()), eingabe="1")
    assert mc.is_radio and vc.is_playing()


@pytest.mark.parametrize("eingabe", ["1", "eins", "https://radio.example/neu Neu"])
def test_radio_von_ausserhalb_wird_abgelehnt(monkeypatch, tmp_path, eingabe):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        ctx = MusicCtx(vc, Member(2, other), OwnerBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe=eingabe)
        assert ctx.texts == [DENIED]
        assert mc.is_radio is False and vc.stop_calls == 0 and vc.is_playing()
        assert mc.current_track == (SONG_URL, "Läuft", 200) and mc.is_playing is True
        cleanup_cog(mc)

    run(body())


def test_radio_senderwechsel_von_ausserhalb_wird_abgelehnt(monkeypatch, tmp_path):
    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path)
        await _start_radio(mc, vc)
        monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
        ctx = MusicCtx(vc, Member(2, other), OwnerBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe="2")
        assert ctx.texts == [DENIED]
        assert mc.radio_station_name == "Eins" and vc.stop_calls == 0
        cleanup_cog(mc)

    run(body())


def test_radio_aus_dem_channel_des_bots_startet(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def body():
        mc, vc, home, _other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        ctx = MusicCtx(vc, Member(2, home), BoomBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe="1")
        assert DENIED not in ctx.texts
        assert mc.is_radio is True and mc.radio_station_name == "Eins"
        cleanup_cog(mc)

    run(body())


def test_radio_vom_owner_startet_immer(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        ctx = MusicCtx(vc, Member(OWNER_ID, other), OwnerBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe="1")
        assert DENIED not in ctx.texts and mc.is_radio is True
        cleanup_cog(mc)

    run(body())


def test_radio_flag_aus_unveraendert(monkeypatch, tmp_path):
    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        ctx = MusicCtx(vc, Member(2, other), BoomBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe="1")
        assert DENIED not in ctx.texts and mc.is_radio is True
        cleanup_cog(mc)

    run(body())


def test_radio_bot_nicht_im_voice_tritt_bei(monkeypatch, tmp_path):
    """Bot in keinem Channel → nichts zu schützen: !radio holt ihn wie bisher."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def body():
        mc, _vc, _home, other, _started = await _music(monkeypatch, tmp_path)
        ctx = MusicCtx(None, Member(2, other), BoomBot())
        await MusicCommands.radio_play.callback(mc, ctx, eingabe="1")
        assert DENIED not in ctx.texts
        assert other.connects == 1, "Auto-Join in den Channel des Rufers"
        cleanup_cog(mc)

    run(body())


def test_radio_liste_und_senderverwaltung_bleiben_frei(monkeypatch, tmp_path):
    """Ohne Argument, delete, rename: fassen die Wiedergabe nicht an."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    monkeypatch.setattr(config, "ADMIN_ROLE_ID", 0)

    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        for eingabe in (None, "rename 2 Zwo", "delete 2"):
            ctx = MusicCtx(vc, Member(2, other), BoomBot())
            await MusicCommands.radio_play.callback(mc, ctx, eingabe=eingabe)
            assert len(ctx.texts) == 1 and ctx.texts != [DENIED], eingabe
        assert vc.stop_calls == 0 and mc.is_radio is False
        cleanup_cog(mc)

    run(body())


TAKEOVER = [
    (MusicCommands.p, SONG_URL),
    (MusicCommands.next_song, f"{SONG_URL}||Song"),
]


@pytest.mark.parametrize("command,eingabe", TAKEOVER)
def test_radio_uebernahme_von_ausserhalb_wird_abgelehnt(monkeypatch, tmp_path, command, eingabe):
    """!p/!next reihen normalerweise nur ein – bei laufendem Radio beenden sie den Sender."""
    async def body():
        mc, vc, _home, other, started = await _music(monkeypatch, tmp_path)
        await _start_radio(mc, vc)
        monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
        ctx = MusicCtx(vc, Member(2, other), OwnerBot())
        await command.callback(mc, ctx, eingabe=eingabe)
        assert ctx.texts == [DENIED]
        assert mc.is_radio is True and vc.is_playing() and vc.stop_calls == 0
        assert not mc.queue and started == [] and mc.dl.extract_calls == []
        cleanup_cog(mc)

    run(body())


@pytest.mark.parametrize("command,eingabe", TAKEOVER)
@pytest.mark.parametrize("flag,wer", [(True, "drin"), (True, "owner"), (False, "draussen")])
def test_radio_uebernahme_erlaubt(monkeypatch, tmp_path, command, eingabe, flag, wer):
    async def body():
        mc, vc, home, other, started = await _music(monkeypatch, tmp_path)
        await _start_radio(mc, vc)
        monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", flag)
        author, bot = {
            "drin": (Member(2, home), BoomBot()),
            "owner": (Member(OWNER_ID, other), OwnerBot()),
            "draussen": (Member(2, other), BoomBot()),
        }[wer]
        ctx = MusicCtx(vc, author, bot)
        await command.callback(mc, ctx, eingabe=eingabe)
        assert DENIED not in ctx.texts
        assert mc.is_radio is False, "der Song übernimmt"
        assert started == [[(SONG_URL, "Song")]]
        cleanup_cog(mc)

    run(body())


@pytest.mark.parametrize("command,eingabe", TAKEOVER)
def test_einreihen_ohne_radio_bleibt_fuer_alle_frei(monkeypatch, tmp_path, command, eingabe):
    """Läuft ein Song, reiht !p/!next von außerhalb nur ein – kein Check."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)

    async def body():
        mc, vc, _home, other, _started = await _music(monkeypatch, tmp_path, song_playing=True)
        mc._kick_prefetch = lambda: None
        ctx = MusicCtx(vc, Member(2, other), BoomBot())
        await command.callback(mc, ctx, eingabe=eingabe)
        assert DENIED not in ctx.texts
        assert list(mc.queue) == [(SONG_URL, "Song")] and vc.stop_calls == 0
        cleanup_cog(mc)

    run(body())


# ---------------------------------------------------------------------------
# Alternativ-Buttons der Suche
# ---------------------------------------------------------------------------

class Interaction:
    def __init__(self, user, client):
        self.user = user
        self.client = client
        self.sent = []
        self.edited = []
        self.response = types.SimpleNamespace(send_message=self._send, edit_message=self._edit)

    async def _send(self, content=None, **kwargs):
        self.sent.append((content, kwargs))

    async def _edit(self, **kwargs):
        self.edited.append(kwargs)


async def _alternative(user, client):
    """Erster Treffer läuft; ein Klick auf Alternative A."""
    mc = build_cog()
    home, other = Channel(10, "Bei"), Channel(20, "Drüben")
    vc = FakeVoiceClient()
    vc.channel = home
    vc._playing = True
    mc.current_track = ("u1", "Erster Treffer", 200)
    view = SearchAutoplayView({"title": "Erster Treffer"},
                              [{"webpage_url": "u2", "title": "Alternative"}], mc, FakeCtx(vc))
    interaction = Interaction(user(home, other), client)
    await view.children[0].callback(interaction)
    return mc, vc, interaction


def _assert_gewechselt(mc, vc, interaction):
    assert interaction.sent == []
    assert interaction.edited == [{"content": t("status.switching_to", title="Alternative"), "view": None}]
    assert vc.stop_calls == 1 and list(mc.queue) == [("u2", "Alternative")]


@pytest.mark.parametrize("user", [
    lambda home, other: Member(2, other),     # anderer Channel
    lambda home, other: Member(2),            # gar nicht im Voice
])
def test_alternative_von_ausserhalb_wird_ephemer_abgelehnt(monkeypatch, user):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    mc, vc, interaction = run(_alternative(user, OwnerBot()))
    # Genau eine Antwort (nie unbeantwortet), nur für den Klickenden sichtbar.
    assert interaction.sent == [(DENIED, {"ephemeral": True})] and interaction.edited == []
    assert vc.stop_calls == 0 and not mc.queue and mc.dl.primed == []


def test_alternative_aus_dem_channel_des_bots(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _assert_gewechselt(*run(_alternative(lambda home, other: Member(2, home), BoomBot())))


def test_alternative_vom_owner(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _assert_gewechselt(*run(_alternative(lambda home, other: Member(OWNER_ID, other), OwnerBot())))


def test_alternative_flag_aus_unveraendert():
    _assert_gewechselt(*run(_alternative(lambda home, other: Member(2, other), BoomBot())))


# ---------------------------------------------------------------------------
# Sprachsteuerung: handle_text → synthetische Message → echte Command-Pipeline
# ---------------------------------------------------------------------------

class _PipelineCtx(commands.Context):
    async def send(self, content=None, **kwargs):
        self.bot.gesendet.append(content)


class _PipelineBot(commands.Bot):
    """Echter commands.Bot (Parser, Checks, invoke) – nur ohne Netz."""

    async def get_context(self, message, *, cls=_PipelineCtx):
        return await super().get_context(message, cls=cls)

    async def is_owner(self, user):
        return getattr(user, "id", None) == OWNER_ID

    async def on_command_error(self, ctx, error):
        raise error


async def _gesprochen(satz, sprecher, vc):
    """Führt einen gesprochenen Satz so aus, wie ihn die DM-Bridge (/command)
    oder das eigene Zuhören bei VoiceListen.handle_text abliefert."""
    bot = _PipelineBot(command_prefix="!", intents=discord.Intents.default(), help_command=None)
    bot.gesendet = []
    bot._connection.user = types.SimpleNamespace(id=999)
    await bot.add_cog(BasicCommands(bot))

    async def antworten(inhalt=None, **kwargs):
        pass   # „verstanden“-Rückmeldung von handle_text, hier ohne Belang

    kanal = types.SimpleNamespace(send=antworten)
    guild = types.SimpleNamespace(id=GUILD.id, voice_client=vc)
    listen = VoiceListen.__new__(VoiceListen)
    listen.bot = bot
    listen.enabled = True
    listen._wake_re = build_wake_re()
    listen._reply_channel = kanal
    listen._ref_message = types.SimpleNamespace(
        content="!listen on", channel=kanal, author=None, guild=guild, attachments=[], _state=None)
    listen._resolve_member = lambda uid, gid=None: sprecher
    ergebnis = await listen.handle_text(satz, user_id=sprecher.id, source="bridge")
    return ergebnis, bot.gesendet


@pytest.fixture
def _ohne_sperrliste(monkeypatch):
    monkeypatch.setattr(config, "VOICE_BLOCKED_USER_IDS", frozenset())


def test_gesprochenes_leave_aus_dem_channel_geht(monkeypatch, _ohne_sperrliste):
    """Wer gehört wird, sitzt im Channel – der neue Check darf ihn nicht aussperren."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    home, _other, vc = _scene()
    ergebnis, gesendet = run(_gesprochen("Yo Bot, hau ab.", Member(2, home), vc))
    assert ergebnis == {"status": "executed", "command": "l", "arg": ""}
    assert vc.disconnected and gesendet == [t("status.left")]


def test_gesprochenes_join_aus_dem_channel_geht(monkeypatch, _ohne_sperrliste):
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    home, _other, vc = _scene()
    _ergebnis, gesendet = run(_gesprochen("Yo Bot, komm mal rein.", Member(2, home), vc))
    assert gesendet == [t("status.moved_to", channel=home.name)]


def test_sprecher_in_fremdem_channel_wird_abgelehnt(monkeypatch, _ohne_sperrliste):
    """DM-Bridge meldet einen Sprecher, der nicht beim Musikbot sitzt (der
    DM-Bot hört in einem anderen Channel): dieselbe Absage wie getippt."""
    monkeypatch.setattr(config, "REQUIRE_SAME_VOICE", True)
    _home, other, vc = _scene()
    _ergebnis, gesendet = run(_gesprochen("Yo Bot, hau ab.", Member(2, other), vc))
    assert gesendet == [DENIED] and not vc.disconnected


def test_gesprochenes_leave_flag_aus_unveraendert(_ohne_sperrliste):
    _home, other, vc = _scene()
    _ergebnis, gesendet = run(_gesprochen("Yo Bot, hau ab.", Member(2, other), vc))
    assert vc.disconnected and gesendet == [t("status.left")]
