"""DM-Bridge: Auth-Helfer und Eingabeprüfung von /speak und /command.

Kaputte Eingaben (JSON ohne Objekt, falsche Feldtypen, unbrauchbare guild_id)
endeten früher als AttributeError/ValueError im Handler – HTTP 500 samt
Traceback im Log statt einer 400. Ein Secret mit Umlaut ließ
hmac.compare_digest werfen und sperrte damit jeden Aufruf von außen aus.
"""
import asyncio
import json
import types

import pytest

from cogs import dm_bridge
from cogs.dm_bridge import DMBridge, _parse_guild_id, _peer_is_loopback, _secret_ok


def run(coro):
    return asyncio.run(coro)


class FakeRequest:
    def __init__(self, body=None, remote="127.0.0.1", headers=None, ctype="application/json"):
        self._body = body
        self.remote = remote
        self.headers = {"Content-Type": ctype, **(headers or {})}

    async def text(self):
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    async def json(self):
        return json.loads(await self.text())

    async def read(self):
        return self._body if isinstance(self._body, bytes) else (await self.text()).encode()


class FakeListen:
    enabled = True

    def __init__(self):
        self.aufrufe = []

    async def handle_text(self, text, *, user_id, guild_id=None, source="bridge"):
        self.aufrufe.append({"text": text, "user_id": user_id, "guild_id": guild_id, "source": source})
        return {"status": "executed"}


class FakeVoiceClient:
    def is_connected(self):
        return True


def baue_bridge(listen=None, guilds=None, voice_clients=()):
    cog = DMBridge.__new__(DMBridge)
    cog.bot = types.SimpleNamespace(
        get_cog=lambda name: listen,
        get_guild=lambda gid: (guilds or {}).get(gid),
        voice_clients=list(voice_clients),
        dm_speaking=False,
    )
    cog._speak_lock = asyncio.Lock()
    return cog


def fehler(antwort):
    return json.loads(antwort.body.decode("utf-8")).get("error")


@pytest.fixture(autouse=True)
def kein_secret(monkeypatch):
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "")


# --- Absender ---------------------------------------------------------------

@pytest.mark.parametrize("remote, erwartet", [
    ("127.0.0.1", True),
    ("127.8.9.10", True),
    ("::1", True),
    ("192.168.1.50", False),
    ("100.101.102.103", False),     # Tailscale
    ("10.0.0.2", False),
    ("fe80::1", False),
    ("kein-host", False),
    ("", False),                    # unbekannter Absender ist nicht „lokal"
    (None, False),
])
def test_peer_is_loopback(remote, erwartet):
    assert _peer_is_loopback(FakeRequest(remote=remote)) is erwartet


# --- Secret -----------------------------------------------------------------

def test_ohne_gesetztes_secret_darf_jeder(monkeypatch):
    """Bestehendes Verhalten (ADR 0004): ohne Secret gibt es keine Prüfung –
    der Start warnt dann, wenn nicht nur auf localhost gelauscht wird."""
    assert _secret_ok(FakeRequest(remote="192.168.1.50")) is True


def test_secret_gilt_nur_fuer_aufrufe_von_aussen(monkeypatch):
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "geheim")
    assert _secret_ok(FakeRequest(remote="127.0.0.1")) is True
    assert _secret_ok(FakeRequest(remote="192.168.1.50")) is False
    assert _secret_ok(FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": "falsch"})) is False
    assert _secret_ok(FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": "geheim"})) is True
    assert _secret_ok(FakeRequest(remote=None, headers={})) is False, "unbekannter Absender braucht das Secret"


def test_secret_mit_umlaut_funktioniert(monkeypatch):
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "geheimnis-äöü")
    assert _secret_ok(FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": "geheimnis-äöü"})) is True
    assert _secret_ok(FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": "geheimnis-aou"})) is False


def test_header_mit_sonderzeichen_ist_schlicht_falsch(monkeypatch):
    """Kein TypeError → 500, auch nicht bei rohen Nicht-UTF-8-Bytes im Header
    (aiohttp dekodiert sie mit surrogateescape)."""
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "geheim")
    for sent in ("gehéim", "\udcff\udcfe"):
        assert _secret_ok(FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": sent})) is False


def test_speak_von_aussen_ohne_secret_abgelehnt(monkeypatch):
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "geheim")
    antwort = run(baue_bridge()._handle_speak(FakeRequest({"path": "x.wav"}, remote="192.168.1.50")))
    assert antwort.status == 401


def test_debug_nur_von_dieser_maschine(monkeypatch):
    monkeypatch.setattr(dm_bridge, "DM_BRIDGE_SECRET", "geheim")
    monkeypatch.setattr(dm_bridge, "snapshot", lambda bot: {"ok": True})
    bridge = baue_bridge()
    von_aussen = FakeRequest(remote="192.168.1.50", headers={"X-DM-Secret": "geheim"})
    assert run(bridge._handle_debug(von_aussen)).status == 403, "auch mit Secret nicht von außen"
    assert run(bridge._handle_debug(FakeRequest(remote=None))).status == 403
    assert run(bridge._handle_debug(FakeRequest(remote="127.0.0.1"))).status == 200


# --- guild_id ---------------------------------------------------------------

@pytest.mark.parametrize("wert, erwartet", [
    (None, (True, None)),
    ("", (True, None)),
    ("123456789012345678", (True, 123456789012345678)),
    (123456789012345678, (True, 123456789012345678)),
    (" 42 ", (True, 42)),
    ("abc", (False, None)),
    ("-5", (False, None)),
    ("1.5", (False, None)),
    (1.5, (False, None)),
    (True, (False, None)),
    ([1], (False, None)),
    ({"id": 1}, (False, None)),
])
def test_parse_guild_id(wert, erwartet):
    assert _parse_guild_id(wert) == erwartet


# --- /command ---------------------------------------------------------------

@pytest.mark.parametrize("body", ["[]", '"nur text"', "5", "null", "[1, 2]"])
def test_command_json_ohne_objekt_ist_400(body):
    antwort = run(baue_bridge(FakeListen())._handle_command(FakeRequest(body)))
    assert antwort.status == 400 and fehler(antwort) == "invalid json"


@pytest.mark.parametrize("body, erwartet", [
    ({"text": 5, "user_id": "1"}, "invalid text"),
    ({"text": ["yo bot"], "user_id": "1"}, "invalid text"),
    ({"text": "yo bot stopp", "user_id": ["1"]}, "invalid user_id"),
    ({"text": "yo bot stopp", "user_id": {"id": 1}}, "invalid user_id"),
    ({"text": "yo bot stopp", "user_id": True}, "invalid user_id"),
    ({"text": "   ", "user_id": "1"}, "missing text"),
])
def test_command_falsche_feldtypen_sind_400(body, erwartet):
    listen = FakeListen()
    antwort = run(baue_bridge(listen)._handle_command(FakeRequest(body)))
    assert antwort.status == 400 and fehler(antwort) == erwartet
    assert listen.aufrufe == []


def test_command_reicht_zahl_als_user_id_und_default_quelle_durch():
    listen = FakeListen()
    antwort = run(baue_bridge(listen)._handle_command(
        FakeRequest({"text": " yo bot stopp ", "user_id": 123, "source": ["kaputt"]})))
    assert antwort.status == 200
    assert listen.aufrufe == [{"text": "yo bot stopp", "user_id": 123, "guild_id": None, "source": "bridge"}]


# --- /speak -----------------------------------------------------------------

@pytest.mark.parametrize("body, status, erwartet", [
    ("[]", 400, "invalid json"),
    ("{kaputt", 400, "invalid json"),
    ({}, 400, "missing path"),
    ({"path": 5}, 400, "invalid path"),
    ({"path": ["a.wav"]}, 400, "invalid path"),
    ({"path": "gibt-es-nicht.wav"}, 404, "file not found"),
    ({"path": "null\x00byte.wav"}, 404, "file not found"),
])
def test_speak_pfad_modus_eingabepruefung(body, status, erwartet):
    antwort = run(baue_bridge()._handle_speak(FakeRequest(body)))
    assert antwort.status == status and fehler(antwort) == erwartet


def test_speak_pfad_modus_kaputte_guild_id_ist_400(tmp_path):
    wav = tmp_path / "satz.wav"
    wav.write_bytes(b"RIFF")
    antwort = run(baue_bridge()._handle_speak(FakeRequest({"path": str(wav), "guild_id": "abc"})))
    assert antwort.status == 400 and fehler(antwort) == "invalid guild_id"


def test_speak_byte_modus_kaputte_guild_id_ist_400():
    request = FakeRequest(b"RIFFdaten", ctype="audio/wav", headers={"X-DM-Guild-Id": "abc"})
    antwort = run(baue_bridge(voice_clients=[FakeVoiceClient()])._handle_speak(request))
    assert antwort.status == 400 and fehler(antwort) == "invalid guild_id"


def test_speak_unbekannte_guild_ist_409(tmp_path):
    wav = tmp_path / "satz.wav"
    wav.write_bytes(b"RIFF")
    antwort = run(baue_bridge()._handle_speak(FakeRequest({"path": str(wav), "guild_id": "42"})))
    assert antwort.status == 409 and fehler(antwort) == "not connected to voice"


def test_speak_ohne_voice_ist_409_und_unbekannter_typ_400(tmp_path):
    wav = tmp_path / "satz.wav"
    wav.write_bytes(b"RIFF")
    assert run(baue_bridge()._handle_speak(FakeRequest({"path": str(wav)}))).status == 409
    assert run(baue_bridge()._handle_speak(FakeRequest(b"x", ctype="audio/wav"))).status == 409
    assert run(baue_bridge()._handle_speak(FakeRequest(b"", ctype="audio/wav"))).status == 400
    assert run(baue_bridge()._handle_speak(FakeRequest("x", ctype="text/plain"))).status == 400
