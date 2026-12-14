"""Real errors reach the speaker (docs/plans/ERROR_SURFACING_PLAN.md).

Three drops were found for "play Portishead Radio" (Pandora 429 underneath):
HA's REST API answers a bare 500, tool_service spoke a generic sentence,
and the coordinator reworded the specialist's terminal sentence. These
tests pin each fix: the websocket service call carries HA's message, the
music route speaks it (after still verifying playback), and a delegated
terminal result passes through the coordinator verbatim.
"""
import asyncio
import json
import os
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orchestrator"))
os.environ.setdefault("LLM_SERVICE_URL",     "http://fake-llm:8002")
os.environ.setdefault("TOOL_SERVICE_URL",    "http://fake-tools:8003")

import tool_service.main as ts  # noqa: E402
import agents  # noqa: E402

MA_MSG = "Playback failed for Portishead Radio - no more tracks available"


# ── ha_call_service: the websocket carries HA's message ─────────────────────

class _FakeWS:
    """Scripted HA websocket: auth handshake, then one call_service result."""
    def __init__(self, result: dict, hello="auth_required", auth="auth_ok"):
        self._result = result
        self.sent: list[dict] = []
        self._inbox = [json.dumps({"type": hello})]
        self._auth = auth

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, raw):
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg["type"] == "auth":
            self._inbox.append(json.dumps({"type": self._auth}))
        elif msg["type"] == "call_service":
            self._inbox.append(json.dumps({"type": "event", "id": 99}))   # unrelated frame, must be skipped
            self._inbox.append(json.dumps({"id": msg["id"], "type": "result", **self._result}))

    async def recv(self):
        return self._inbox.pop(0)


def _install_fake_websockets(ws: _FakeWS):
    mod = types.ModuleType("websockets")
    mod.connect = lambda *a, **kw: ws
    return patch.dict(sys.modules, {"websockets": mod})


@pytest.mark.asyncio
async def test_call_service_success_sends_target_and_data():
    ws = _FakeWS({"success": True, "result": {}})
    with _install_fake_websockets(ws), patch.object(ts, "HA_TOKEN", "tok"):
        await ts.ha_call_service("music_assistant", "play_media", {"media_id": "x"},
                                 target={"entity_id": ["media_player.a"]})
    call = [m for m in ws.sent if m["type"] == "call_service"][0]
    assert call["domain"] == "music_assistant" and call["service"] == "play_media"
    assert call["service_data"] == {"media_id": "x"} and call["target"] == {"entity_id": ["media_player.a"]}
    assert ws.sent[0] == {"type": "auth", "access_token": "tok"}


@pytest.mark.asyncio
async def test_call_service_failure_raises_with_ha_message():
    ws = _FakeWS({"success": False, "error": {"code": "home_assistant_error", "message": MA_MSG}})
    with _install_fake_websockets(ws), patch.object(ts, "HA_TOKEN", "tok"):
        with pytest.raises(ts.HAServiceError) as ei:
            await ts.ha_call_service("music_assistant", "play_media", {"media_id": "x"})
    assert str(ei.value) == MA_MSG


@pytest.mark.asyncio
async def test_call_service_bad_token_is_specific():
    ws = _FakeWS({"success": True}, auth="auth_invalid")
    with _install_fake_websockets(ws), patch.object(ts, "HA_TOKEN", "tok"):
        with pytest.raises(ts.HAServiceError) as ei:
            await ts.ha_call_service("x", "y")
    assert "rejected the token" in str(ei.value)


@pytest.mark.asyncio
async def test_call_service_unreachable_is_specific():
    mod = types.ModuleType("websockets")

    def boom(*a, **kw):
        raise OSError("connect refused")
    mod.connect = boom
    with patch.dict(sys.modules, {"websockets": mod}):
        with pytest.raises(ts.HAServiceError) as ei:
            await ts.ha_call_service("x", "y")
    assert "unreachable" in str(ei.value)


# ── /music: HA's message is what gets spoken; playback is still verified ───

PLAYERS = [{"entity_id": "media_player.kitchen_ma", "name": "kitchen voice pe", "area": "Kitchen",
            "state": "idle", "type": "player", "device_key": "up1"}]


class _Resp:
    def __init__(self, body, status_code=200):
        self._body, self.status_code, self.text = body, status_code, json.dumps(body)

    def json(self):
        return self._body


class FakeHA:
    """httpx stand-in for the reads (template + state polls)."""
    playing = False
    shuffle = False          # the player's own shuffle attribute
    title = "Glory Box"      # what the player reports; a successful play changes it

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        assert url.endswith("/api/template"), url          # play_media no longer goes over REST
        return _Resp({"players": PLAYERS, "origin_key": ""})

    async def get(self, url, headers=None):
        return _Resp({"state": "playing" if FakeHA.playing else "idle",
                      "attributes": {"media_artist": "Portishead", "media_title": FakeHA.title,
                                     "media_content_id": f"ytmusic://track/{FakeHA.title}",
                                     "shuffle": FakeHA.shuffle}})


async def exact_search(text, media_types, limit):
    """A resolver search that answers one item named exactly as searched,
    of the first type asked, its URI the name (see music_env)."""
    mt = media_types[0]
    return {"radio" if mt == "radio" else f"{mt}s": [
        {"name": text, "uri": text, "media_type": mt, "provider": "test",
         "provider_mappings": [{"provider_domain": "test"}]}]}


@pytest.fixture
def music_env():
    FakeHA.playing = False
    FakeHA.shuffle = False
    FakeHA.title = "Glory Box"
    # fail: message raised on play_media; fail_if: raise only when it returns
    # True for the service data; plays_anyway: the player starts the new
    # item even though the call raised (MA, 2026-09-04).
    # station_item: MA's music/item_by_name answer for a radio request
    # (an Exception is raised instead); ma_calls records the lookups.
    # The resolver's search answers one item named exactly as searched, of
    # the first type asked (the artist for an untyped request), its URI the
    # name: since M61-step2 only an exact match plays, and the play and
    # verify these tests are about start from one (before, the words went
    # to Music Assistant literally). real_search_each: the unpatched search,
    # for fixtures that answer MA's search themselves.
    env = types.SimpleNamespace(calls=[], fail=None, fail_if=None, plays_anyway=False,
                                station_item=None, ma_calls=[], real_search_each=ts._search_each)

    async def no_sleep(_):
        return None

    async def fake_call(domain, service, service_data=None, target=None):
        env.calls.append((domain, service, service_data, target))
        if service == "play_media":
            failing = env.fail and (env.fail_if is None or env.fail_if(service_data))
            if not failing or env.plays_anyway:
                FakeHA.playing, FakeHA.title = True, f"new: {service_data['media_id']}"
            if failing:
                raise ts.HAServiceError(env.fail)
        if service == "shuffle_set":                 # the player takes the setting
            FakeHA.shuffle = service_data["shuffle"]

    async def fake_ma(command, _timeout=20, **args):
        env.ma_calls.append((command, args))
        if isinstance(env.station_item, Exception):
            raise env.station_item
        return env.station_item

    with patch.object(ts.httpx, "AsyncClient", FakeHA), \
         patch.object(ts.asyncio, "sleep", new=no_sleep), \
         patch.object(ts, "ha_call_service", new=fake_call), \
         patch.object(ts, "ma_command", new=fake_ma), \
         patch.object(ts, "_search_each", new=exact_search), \
         patch.object(ts, "HA_TOKEN", "t"), \
         patch.object(ts, "MUSIC_DEFAULT_PLAYER", "media_player.kitchen_ma"), \
         patch.object(ts.config_loader.current().music.verify, "timeout_s", 0):
        yield env


def test_music_failure_speaks_ha_message(music_env):
    music_env.fail = MA_MSG
    resp = TestClient(ts.app).post("/music", json={"query": "Portishead Radio", "media_type": "radio"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == MA_MSG                      # verbatim, no "(HTTP 500)"
    domain, service, data, target = music_env.calls[0]
    assert (domain, service) == ("music_assistant", "play_media")
    assert data == {"media_id": "Portishead Radio", "media_type": "radio", "enqueue": "replace"}
    assert target == {"entity_id": ["media_player.kitchen_ma"]}


def test_music_failure_without_subject_gets_a_prefix(music_env):
    music_env.fail = "Home Assistant is unreachable (OSError)."
    resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == "Home Assistant is unreachable (OSError)."
    music_env.fail = "Unknown error"
    resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.json()["detail"] == "Playback failed: Unknown error"


def test_music_failure_unwraps_ma_list_repr(music_env):
    """MA: "Could not resolve ['Zorblax Radio'] to playable media item" — a
    TTS engine would read the brackets and quotes aloud."""
    music_env.fail = "Could not resolve ['Zorblax Radio'] to playable media item"
    resp = TestClient(ts.app).post("/music", json={"query": "Zorblax Radio", "media_type": "radio"})
    assert resp.json()["detail"] == "Playback failed: Could not resolve Zorblax Radio to playable media item"


def test_music_failed_call_but_player_plays_is_success(music_env):
    """MA has failed the call and played anyway (2026-09-04, 'put on some jazz')."""
    music_env.fail = MA_MSG
    music_env.plays_anyway = True
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "playing" and resp.json()["title"] == "new: jazz"


def test_music_success_path_unchanged(music_env):
    FakeHA.playing = True
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Portishead"})
    assert resp.status_code == 200 and resp.json()["player"] == "the Kitchen speaker"


# ── Verify the change, not the state (2026-09-30) ──────────────────────────

def test_music_failed_call_with_old_music_still_playing_is_a_failure(music_env):
    """"Deep house chill music" failed to resolve while Fountains of Wayne was
    playing; the old check saw `playing` and spoke the old track as the new."""
    FakeHA.playing, FakeHA.title = True, "All Kinds Of Time"
    music_env.fail = "Could not resolve ['deep house chill music'] to playable media item"
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 0.2):
        resp = TestClient(ts.app).post("/music", json={"query": "deep house chill music"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == "Playback failed: Could not resolve deep house chill music to playable media item"


def test_music_success_reports_the_new_track_not_the_old_one(music_env):
    FakeHA.playing, FakeHA.title = True, "All Kinds Of Time"
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Portishead"})
    assert resp.status_code == 200 and resp.json()["title"] == "new: Portishead"


def test_music_asking_for_what_is_already_playing_succeeds_at_the_deadline(music_env):
    FakeHA.playing, FakeHA.title = True, "new: jazz"      # the call "replays" the same item
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 0.2):
        resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.status_code == 200 and resp.json()["title"] == "new: jazz"


def test_music_unresolved_with_media_type_is_not_blindly_retried(music_env):
    """An untyped retry played Akon for "zzqx florbent nonexistent" (2026-09-30)."""
    FakeHA.playing, FakeHA.title = True, "All Kinds Of Time"
    music_env.fail = "Could not resolve ['deep house chill music'] to playable media item"
    music_env.fail_if = lambda data: "media_type" in data
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 0.2):
        resp = TestClient(ts.app).post("/music", json={"query": "deep house chill music",
                                                       "media_type": "radio"})
    assert resp.status_code == 502
    assert [sv for _, sv, _, _ in music_env.calls] == ["play_media"]


def test_music_other_failures_are_not_retried(music_env):
    music_env.fail = MA_MSG
    resp = TestClient(ts.app).post("/music", json={"query": "Portishead Radio", "media_type": "radio"})
    assert resp.status_code == 502
    assert [sv for _, sv, _, _ in music_env.calls] == ["play_media"]


def test_music_resolve_miss_fails_without_the_verify_poll(music_env):
    """'zxqv radio' took 9.8 s to fail: the poll waited out its deadline after
    HA had already said nothing matched (2026-10-21)."""
    music_env.fail = "Could not resolve ['zxqv radio'] to playable media item"
    polls = []

    async def counting_sleep(secs):
        polls.append(secs)

    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5), \
         patch.object(ts.asyncio, "sleep", new=counting_sleep):
        resp = TestClient(ts.app).post("/music", json={"query": "zxqv radio", "media_type": "radio"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == "Playback failed: Could not resolve zxqv radio to playable media item"
    assert polls == []


def test_music_other_failure_still_polls(music_env):
    """Only the resolve miss skips the poll; a 500 can still start playback.
    Counted as state reads after the call, not sleeps: since M44 step 2 the
    first read runs at once, so a zero deadline reads once and never sleeps."""
    music_env.fail = MA_MSG
    reads = []
    get_state = ts._get_state

    async def counting_get_state(client, headers, entity):
        reads.append(len(music_env.calls))           # play_media calls made so far
        return await get_state(client, headers, entity)

    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 0), \
         patch.object(ts, "_get_state", new=counting_get_state):
        resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.status_code == 502
    assert [n for n in reads if n >= 1]               # read after the failed call


# ── Pandora station: named, and whether this play created it (2026-10-21) ──

SEED_ITEM = {"item_id": "seed:AR:70895", "provider": "pandora", "name": "Orbital Radio",
             "uri": "pandora://radio/seed:AR:70895",
             "provider_mappings": [{"provider_domain": "pandora", "item_id": "seed:AR:70895"}]}
LIBRARY_STATION = {"item_id": "251", "provider": "library", "name": "Santana Radio",
                   "uri": "library://radio/251",
                   "provider_mappings": [{"provider_domain": "pandora", "item_id": "181450207056112163"}]}


def test_music_radio_names_a_new_pandora_station_and_plays_it_by_uri(music_env):
    music_env.station_item = SEED_ITEM
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Orbital radio", "media_type": "radio"})
    assert resp.status_code == 200
    assert resp.json()["station"] == {"name": "Orbital Radio", "created": True}
    assert music_env.ma_calls == [("music/item_by_name", {"name": "Orbital radio", "media_type": "radio"})]
    assert music_env.calls[0][2] == {"media_id": "pandora://radio/seed:AR:70895", "media_type": "radio", "enqueue": "replace"}


def test_music_radio_names_an_existing_pandora_station(music_env):
    music_env.station_item = LIBRARY_STATION
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Santana radio", "media_type": "radio"})
    assert resp.json()["station"] == {"name": "Santana Radio", "created": False}
    assert music_env.calls[0][2]["media_id"] == "library://radio/251"


def test_music_radio_from_another_provider_has_no_station(music_env):
    music_env.station_item = {"item_id": "s123", "provider": "tunein", "name": "KEXP",
                              "uri": "tunein://radio/s123",
                              "provider_mappings": [{"provider_domain": "tunein"}]}
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "KEXP", "media_type": "radio"})
    assert "station" not in resp.json()
    assert music_env.calls[0][2]["media_id"] == "KEXP"


def test_music_station_lookup_failure_leaves_it_to_the_resolver(music_env):
    music_env.station_item = ts.MAError("Music Assistant is unreachable (OSError).")
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Orbital radio", "media_type": "radio"})
    assert resp.status_code == 200 and "station" not in resp.json()
    assert music_env.calls[0][2]["media_id"] == "Orbital radio"


def test_music_failed_new_station_play_claims_no_station(music_env):
    """Pandora refused the create ("Station limit reached"): nothing played, nothing claimed."""
    music_env.station_item = SEED_ITEM
    music_env.fail = "Playback failed for Orbital Radio - Station limit reached"
    resp = TestClient(ts.app).post("/music", json={"query": "Orbital radio", "media_type": "radio"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == music_env.fail


def test_music_non_radio_requests_skip_the_station_lookup(music_env):
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        TestClient(ts.app).post("/music", json={"query": "Orbital", "media_type": "artist"})
    # No station lookup. (A named request does search since the resolver,
    # MUSIC_TASTE_AGENT_PLAN step 2 — that is not a station lookup.)
    assert [c for c, _ in music_env.ma_calls if c == "music/item_by_name"] == []


def test_music_unresolved_without_media_type_is_not_retried(music_env):
    music_env.fail = "Could not resolve ['zzz'] to playable media item"
    resp = TestClient(ts.app).post("/music", json={"query": "zzz"})
    assert resp.status_code == 502
    assert [sv for _, sv, _, _ in music_env.calls] == ["play_media"]


# ── Shuffle: a player setting, set explicitly on every play (2026-09-16) ────

def test_music_shuffle_requested_sets_the_player_and_reports_it(music_env):
    FakeHA.playing = True
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Video Games Pretty Songs",
                                                       "media_type": "playlist", "shuffle": True})
    assert resp.status_code == 200
    assert resp.json()["shuffle"] is True                    # read back from the player
    services = [(d, sv, data) for d, sv, data, _ in music_env.calls]
    # before the play: MA shuffles only what comes after the current
    # track, so set afterwards the playlist opens on its track 1 (2026-10-21)
    assert services[0] == ("media_player", "shuffle_set", {"shuffle": True})
    assert services[1][:2] == ("music_assistant", "play_media")
    assert len(services) == 2
    assert music_env.calls[0][3] == {"entity_id": ["media_player.kitchen_ma"]}


def test_music_shuffle_refused_before_play_is_retried_after(music_env):
    FakeHA.playing = True
    refused = []

    async def dynamic_until_played(domain, service, service_data=None, target=None):
        if service == "shuffle_set" and not refused:          # a radio queue refuses it
            refused.append(1)
            music_env.calls.append((domain, service, service_data, target))
            raise ts.HAServiceError("Invalid or unsupported command")
        return await fake(domain, service, service_data, target)
    fake = ts.ha_call_service
    with patch.object(ts, "ha_call_service", new=dynamic_until_played), \
         patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Video Games Pretty Songs",
                                                       "media_type": "playlist", "shuffle": True})
    assert resp.status_code == 200 and resp.json()["shuffle"] is True
    assert [sv for _, sv, _, _ in music_env.calls] == ["shuffle_set", "play_media", "shuffle_set"]


def test_music_without_shuffle_turns_a_shuffling_player_off(music_env):
    FakeHA.playing = True
    FakeHA.shuffle = True                                     # left on by an earlier request
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "Daisies of the Galaxy", "media_type": "album"})
    assert resp.status_code == 200
    assert resp.json()["shuffle"] is False
    assert [sv for _, sv, _, _ in music_env.calls] == ["shuffle_set", "play_media"]
    assert music_env.calls[0][2] == {"shuffle": False}


def test_music_no_shuffle_call_when_the_player_already_matches(music_env):
    FakeHA.playing = True
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        resp = TestClient(ts.app).post("/music", json={"query": "jazz"})
    assert resp.status_code == 200 and resp.json()["shuffle"] is False
    assert [sv for _, sv, _, _ in music_env.calls] == ["play_media"]


# ── coordinator passthrough: a delegated terminal result is relayed verbatim ─

def _streams(coordinator_calls: list, home_calls: list, synth_text="Rewritten by the coordinator."):
    """fake llm.stream that tells agents apart by their system prompt and
    counts rounds per agent."""
    coord_prompt = agents.COORDINATOR.system_prompt[:60]
    home_prompt = agents.AGENTS["music"].system_prompt[:60]   # the music agent since M43

    async def fake_stream(messages, model, tools=None, **kw):
        system = messages[0]["content"]
        if system.startswith(coord_prompt):
            coordinator_calls.append(messages)
            if len(coordinator_calls) == 1:
                yield {"tool_calls": [{"id": "c1", "function": {"name": "ask_music",
                                                                 "arguments": {"query": "play Portishead Radio"}}}]}
            else:
                yield {"token": synth_text}
        elif system.startswith(home_prompt):
            home_calls.append(messages)
            if len(home_calls) == 1:
                yield {"tool_calls": [{"id": "h1", "function": {"name": "play_music",
                                                                 "arguments": {"query": "Portishead Radio",
                                                                               "media_type": "radio"}}}]}
            else:
                yield {"token": "home synthesis"}
        else:
            raise AssertionError("unexpected agent")
        yield {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    return fake_stream


@pytest.mark.asyncio
async def test_delegated_terminal_failure_passes_through_verbatim():
    coord, home = [], []

    async def fake_execute(name, args, **kw):
        assert name == "play_music"
        return agents.tools.failure(
            f"[Could not play music: {MA_MSG}]\nPlayback FAILED — tell the user it failed and why.")

    with patch("agents.llm.stream", new=_streams(coord, home)), \
         patch("agents.tools.execute", new=fake_execute):
        events = [ev async for ev in agents.run_stream(agents.COORDINATOR, "play Portishead Radio", [])]

    text = "".join(e["text"] for e in events if e["type"] == "token")
    assert text == f"I couldn't play that. {MA_MSG}"           # the specialist's sentence, untouched
    assert len(coord) == 1 and len(home) == 1                  # no synthesis round anywhere
    done = [e for e in events if e["type"] == "done"][0]
    assert done["ok"] is True and done["terminal"] == "ask_music"


@pytest.mark.asyncio
async def test_delegated_terminal_success_passes_through_verbatim():
    coord, home = [], []

    async def fake_execute(name, args, **kw):
        return agents.tools.ToolResult("[Music playing: Glory Box by Portishead on the Kitchen speaker]")

    with patch("agents.llm.stream", new=_streams(coord, home)), \
         patch("agents.tools.execute", new=fake_execute):
        events = [ev async for ev in agents.run_stream(agents.COORDINATOR, "play Portishead", [])]

    text = "".join(e["text"] for e in events if e["type"] == "token")
    assert text == "Now playing Glory Box by Portishead on the Kitchen speaker."
    assert len(coord) == 1


@pytest.mark.asyncio
async def test_non_terminal_delegation_still_synthesizes():
    """A specialist answering with ordinary text is still relayed by the
    coordinator's own round — only terminal results skip it."""
    coord, home = [], []
    coord_prompt = agents.COORDINATOR.system_prompt[:60]

    async def fake_stream(messages, model, tools=None):
        if messages[0]["content"].startswith(coord_prompt):
            coord.append(1)
            if len(coord) == 1:
                yield {"tool_calls": [{"id": "c1", "function": {"name": "ask_home",
                                                                 "arguments": {"query": "hot tub temp"}}}]}
            else:
                yield {"token": "The hot tub is at 102 degrees."}
        else:
            home.append(1)
            yield {"token": "102°F, heater on."}
        yield {"usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    with patch("agents.llm.stream", new=fake_stream):
        events = [ev async for ev in agents.run_stream(agents.COORDINATOR, "how warm is the hot tub", [])]

    text = "".join(e["text"] for e in events if e["type"] == "token")
    assert text == "The hot tub is at 102 degrees."
    assert len(coord) == 2 and len(home) == 1
    assert "terminal" not in [e for e in events if e["type"] == "done"][0]


@pytest.mark.asyncio
async def test_run_delegated_reports_terminal_flag():
    async def fake_stream(messages, model, tools=None, **kw):
        yield {"tool_calls": [{"id": "h1", "function": {"name": "play_music", "arguments": {"query": "x"}}}]}
        yield {"usage": {}}

    async def fake_execute(name, args, **kw):
        return agents.tools.ToolResult("[Music playing: x on the Office speaker]")

    with patch("agents.llm.stream", new=fake_stream), patch("agents.tools.execute", new=fake_execute):
        text, terminal, failed, handback = await agents.run_delegated(agents.AGENTS["music"], "play x", [])
    assert terminal is True and failed is False and handback is None and text.startswith("Now playing x")
    # run() keeps its old contract
    with patch("agents.llm.stream", new=fake_stream), patch("agents.tools.execute", new=fake_execute):
        assert await agents.run(agents.AGENTS["music"], "play x", []) == text
