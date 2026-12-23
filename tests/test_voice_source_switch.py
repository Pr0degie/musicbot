"""Tests für die Quellen-Weiche und den Audio-Pfad des eigenen Zuhörens.

Kernanforderung: sitzt der DM-Bot (KI-Dungeon-Master) im Voice-Channel, läuft
im Musikbot KEIN eigenes Sprachmodell. Er transkribiert ohnehin schon – ein
zweites Whisper daneben wäre doppelte Arbeit und doppelter VRAM.

Die Kosten sind asymmetrisch: Abschalten ist gratis und muss sofort passieren,
Anschalten kostet Ladezeit und VRAM und wartet deshalb eine Karenz ab.
"""
import asyncio
import types

import pytest

import config
from cogs.voice_listen import VoiceListen
from utils.nl_parser import build_wake_re


def run(coro):
    return asyncio.run(coro)


DM_BOT_ID = 555


class FakeMember:
    def __init__(self, uid, name="Wer", bot=False):
        self.id = uid
        self.display_name = name
        self.bot = bot
        self.voice = types.SimpleNamespace(channel=object())


class FakeVoiceClient:
    def __init__(self, members):
        self.channel = types.SimpleNamespace(members=members, name="Allgemein")


def baue_cog(members=(), monkeypatch=None):
    cog = VoiceListen.__new__(VoiceListen)
    cog.bot = types.SimpleNamespace(
        voice_clients=[FakeVoiceClient(list(members))] if members else [],
        dm_speaking=False,
    )
    cog.enabled = True
    cog._wake_re = build_wake_re()
    cog._ref_message = None
    cog._reply_channel = None
    cog._model = None
    cog._model_info = ""
    cog._sink = None
    cog._buffers = None
    cog._own_listening = False
    cog._reeval_task = None
    return cog


# --- Erkennung --------------------------------------------------------------

def test_dm_bot_im_channel_wird_erkannt(monkeypatch):
    monkeypatch.setattr(config, "DM_BOT_USER_ID", DM_BOT_ID)
    cog = baue_cog([FakeMember(1), FakeMember(DM_BOT_ID, "DMBot", bot=True)])
    assert cog._bridge_present() is True


def test_ohne_dm_bot_im_channel_keine_weiche(monkeypatch):
    monkeypatch.setattr(config, "DM_BOT_USER_ID", DM_BOT_ID)
    cog = baue_cog([FakeMember(1), FakeMember(2)])
    assert cog._bridge_present() is False


def test_fremder_bot_loest_die_weiche_nicht_aus(monkeypatch):
    """Ein Recording-Bot oder Soundboard darf das Zuhören nicht abschalten –
    ein Verhalten, das niemand debuggen will."""
    monkeypatch.setattr(config, "DM_BOT_USER_ID", DM_BOT_ID)
    cog = baue_cog([FakeMember(1), FakeMember(999, "Craig", bot=True)])
    assert cog._bridge_present() is False


def test_ohne_konfigurierte_id_gibt_es_keine_weiche(monkeypatch):
    monkeypatch.setattr(config, "DM_BOT_USER_ID", 0)
    cog = baue_cog([FakeMember(DM_BOT_ID, "DMBot", bot=True)])
    assert cog._bridge_present() is False


# --- Umschalten -------------------------------------------------------------

@pytest.fixture
def cog_mit_protokoll(monkeypatch):
    monkeypatch.setattr(config, "DM_BOT_USER_ID", DM_BOT_ID)
    monkeypatch.setattr(config, "VOICE_CONTROL", True)
    monkeypatch.setattr(config, "VOICE_OWN_LISTEN", True)
    cog = baue_cog([FakeMember(1)])
    cog.protokoll = []

    async def start():
        cog.protokoll.append("start")
        cog._own_listening = True
        return True

    async def stop(release_model=False):
        cog.protokoll.append(f"stop(release_model={release_model})")
        cog._own_listening = False

    cog._start_own_listening = start
    cog._stop_own_listening = stop
    cog._antworten = lambda text: asyncio.sleep(0)
    return cog


def test_dm_bot_kommt_modell_wird_sofort_freigegeben(cog_mit_protokoll):
    cog = cog_mit_protokoll
    cog._own_listening = True
    cog.bot.voice_clients[0].channel.members.append(FakeMember(DM_BOT_ID, "DMBot", bot=True))

    run(cog._reevaluate(grace=0.01))

    assert cog.protokoll == ["stop(release_model=True)"]
    assert cog._own_listening is False


def test_dm_bot_geht_eigenes_zuhoeren_startet_nach_karenz(cog_mit_protokoll):
    cog = cog_mit_protokoll
    run(cog._reevaluate(grace=0.01))
    assert cog.protokoll == ["start"]


def test_kurzer_reconnect_des_dm_bots_loest_kein_ladepingpong_aus(cog_mit_protokoll):
    """Anschalten kostet Ladezeit und VRAM – ein Reconnect darf das nicht
    jedes Mal auslösen."""
    cog = cog_mit_protokoll

    async def szenario():
        aufgabe = asyncio.create_task(cog._reevaluate(grace=0.15))
        await asyncio.sleep(0.05)
        # DM-Bot kommt während der Karenz zurück
        cog.bot.voice_clients[0].channel.members.append(
            FakeMember(DM_BOT_ID, "DMBot", bot=True))
        await aufgabe

    run(szenario())
    assert cog.protokoll == [], "während der Karenz zurückgekehrt -> kein Start"


def test_ohne_own_listen_flag_wird_nie_selbst_gestartet(cog_mit_protokoll, monkeypatch):
    monkeypatch.setattr(config, "VOICE_OWN_LISTEN", False)
    run(cog_mit_protokoll._reevaluate(grace=0.01))
    assert cog_mit_protokoll.protokoll == []


def test_listen_off_beendet_das_eigene_zuhoeren_und_gibt_das_modell_frei(cog_mit_protokoll, monkeypatch):
    """„Ich höre nicht mehr zu“ muss stimmen: ohne den Stopp blieben Empfänger
    und Modell, und jede Äußerung würde weiter transkribiert."""
    monkeypatch.setattr(config, "ADMIN_ROLE_ID", 0)
    cog = cog_mit_protokoll
    cog._own_listening = True
    gesendet = []

    async def send(text):
        gesendet.append(text)

    ctx = types.SimpleNamespace(bot=cog.bot, author=FakeMember(1), send=send)

    run(VoiceListen.listen_cmd.callback(cog, ctx, "off"))

    assert cog.enabled is False
    assert cog.protokoll == ["stop(release_model=True)"]
    assert cog._own_listening is False
    assert len(gesendet) == 1


# --- Audio-Pfad -------------------------------------------------------------

def test_fehler_in_einem_segment_beendet_den_flush_loop_nicht():
    """tasks.loop stoppt bei einer Exception endgültig – das Zuhören wäre dann
    still aus, obwohl _own_listening weiter True meldet."""
    cog = baue_cog([FakeMember(1)])
    cog._buffers = types.SimpleNamespace(due=lambda now: [(1, b"a"), (2, b"b")])
    verarbeitet = []

    async def segment(user_id, pcm):
        if user_id == 1:
            raise RuntimeError("Chat-Rückmeldung gescheitert")
        verarbeitet.append(user_id)

    cog._verarbeite_segment = segment

    run(VoiceListen._flush_loop.coro(cog))

    assert verarbeitet == [2], "das zweite Segment läuft trotz des Fehlers im ersten"


def test_segment_laeuft_durch_stt_und_parser_bis_zum_befehl(monkeypatch):
    """Die ganze Kette ohne GPU und ohne voice_recv: die Transkription wird an
    ihrer Modulgrenze ersetzt."""
    pytest.importorskip("numpy")  # optionales Voice-Paket (requirements-voice.txt), wie test_pcm.py
    monkeypatch.setattr(config, "VOICE_BLOCKED_USER_IDS", frozenset())
    sprecher = FakeMember(1, "Mitglied")
    cog = baue_cog([sprecher])

    gesendet = []
    kontexte = []

    class Kanal:
        async def send(self, inhalt=None, **kw):
            gesendet.append(inhalt)
            return types.SimpleNamespace(content=inhalt, channel=self, author=None)

    async def get_context(message):
        ctx = types.SimpleNamespace(message=message, command="p",
                                    author=message.author, channel=message.channel)
        kontexte.append(ctx)
        return ctx

    kanal = Kanal()
    cog._reply_channel = kanal
    cog._ref_message = types.SimpleNamespace(content="!listen on", channel=kanal,
                                             author=sprecher)
    cog.bot.get_context = get_context
    cog.bot.invoke = lambda ctx: asyncio.sleep(0)
    cog._resolve_member = lambda uid, gid=None: sprecher
    # Modulgrenze: statt Whisper ein festes Transkript.
    cog._transcribe = lambda audio: "Yo Bot, spiel mal Bohemian Rhapsody."

    # Amplitude 16384 (~-6 dBFS) – muss das Rauschgate passieren.
    run(cog._verarbeite_segment(1, b"\x00\x40" * 48000))

    assert [k.message.content for k in kontexte] == ["!p Bohemian Rhapsody"]


def test_zu_leises_segment_erreicht_die_gpu_nicht(monkeypatch):
    """Rauschgate: Tastaturklicks und Lüfter sollen nichts kosten."""
    pytest.importorskip("numpy")  # optionales Voice-Paket (requirements-voice.txt), wie test_pcm.py
    sprecher = FakeMember(1, "Mitglied")
    cog = baue_cog([sprecher])
    aufrufe = []
    cog._transcribe = lambda audio: aufrufe.append(audio) or "egal"
    cog._resolve_member = lambda uid, gid=None: sprecher

    run(cog._verarbeite_segment(1, b"\x00\x00" * 48000))   # reine Stille

    assert aufrufe == []


# --- Hilfe beim Einrichten --------------------------------------------------

def test_fremde_bots_werden_mit_id_gemeldet(monkeypatch):
    """Ohne DM_BOT_USER_ID greift die Weiche nicht. Statt den Nutzer die ID
    von Hand suchen zu lassen, nennt der Bot sie - er sieht sie ohnehin."""
    monkeypatch.setattr(config, "DM_BOT_USER_ID", 0)
    eigener = FakeMember(42, "MusikBot", bot=True)
    cog = baue_cog([FakeMember(1, "Mitglied"),
                    FakeMember(DM_BOT_ID, "DungeonMaster", bot=True),
                    eigener])
    cog.bot.user = eigener

    fremde = cog._fremde_bots()

    assert [(m.display_name, m.id) for m in fremde] == [("DungeonMaster", DM_BOT_ID)], \
        "der eigene Bot darf nicht in der Liste stehen"


def test_bei_gesetzter_id_wird_nicht_mehr_gemeldet(monkeypatch):
    monkeypatch.setattr(config, "DM_BOT_USER_ID", DM_BOT_ID)
    cog = baue_cog([FakeMember(DM_BOT_ID, "DungeonMaster", bot=True)])
    cog.bot.user = FakeMember(42, "MusikBot", bot=True)

    assert cog._fremde_bots() == []


# --- Der Musikbot selbst wechselt den Channel -------------------------------

EIGENE_ID = 42


def _eigener_wechsel(cog, vorher, nachher):
    """Feuert das Voice-Event des Musikbots und wartet die Auswertung ab."""
    async def szenario():
        echt = cog._reevaluate
        cog._reevaluate = lambda: echt(grace=0.01)
        cog.bot.user = FakeMember(EIGENE_ID, "MusikBot", bot=True)
        await cog.on_voice_state_update(
            cog.bot.user, types.SimpleNamespace(channel=vorher), types.SimpleNamespace(channel=nachher))
        if cog._reeval_task:
            await cog._reeval_task

    run(szenario())


def test_eigener_wechsel_zum_dm_bot_beendet_das_eigene_zuhoeren(cog_mit_protokoll):
    """!j in den Channel des DM-Bots: dessen Voice-Zustand ändert sich nicht,
    es kommt also kein Event von ihm. Sonst liefe jeder Satz doppelt."""
    cog = cog_mit_protokoll
    cog._own_listening = True
    vorher = cog.bot.voice_clients[0].channel
    nachher = types.SimpleNamespace(members=[FakeMember(DM_BOT_ID, "DMBot", bot=True)], name="Runde")
    cog.bot.voice_clients[0].channel = nachher

    _eigener_wechsel(cog, vorher, nachher)
    assert cog.protokoll == ["stop(release_model=True)"]


def test_eigener_wechsel_weg_vom_dm_bot_schaltet_das_zuhoeren_wieder_ein(cog_mit_protokoll):
    cog = cog_mit_protokoll
    vorher = types.SimpleNamespace(members=[FakeMember(DM_BOT_ID, "DMBot", bot=True)], name="Runde")
    _eigener_wechsel(cog, vorher, cog.bot.voice_clients[0].channel)
    assert cog.protokoll == ["start"]


def test_eigenes_mute_und_erster_beitritt_loesen_nichts_aus(cog_mit_protokoll):
    cog = cog_mit_protokoll
    kanal = cog.bot.voice_clients[0].channel
    _eigener_wechsel(cog, kanal, kanal)
    _eigener_wechsel(cog, None, kanal)
    assert cog.protokoll == [] and cog._reeval_task is None
