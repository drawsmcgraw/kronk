"""Shuffle through Kronk's play_music tool (2026-09-16).

"Shuffle my YouTube playlist X" fell through the blueprint to Kronk, whose
tool had no shuffle at all, so the playlist played front to back. The tool
now carries a `shuffle` flag; tool_service sets it on the player (see
test_error_surfacing) and reports the player's own state back, which is
what gets spoken.

Since work item M61-step2 every named play asks for candidates, home's
too: home names them when it hands a play that is not exact back.
"""
from types import SimpleNamespace

import pytest

import agents
import tools


class _Client:
    def __init__(self, shuffle_reported, station=None):
        self.sent = None
        self._shuffle = shuffle_reported
        self._station = station

    async def post(self, url, json=None):
        self.sent = (url, json)
        body = {"player": "the Kitchen speaker", "title": "City Ruins", "artist": "Keiichi Okabe",
                "shuffle": self._shuffle}
        if self._station:
            body["station"] = self._station
        return SimpleNamespace(status_code=200, json=lambda: body)


@pytest.mark.asyncio
async def test_shuffle_travels_and_is_spoken():
    c = _Client(shuffle_reported=True)
    out = await tools._tool_play_music(c, {"query": "Video Games Pretty Songs",
                                           "media_type": "playlist", "shuffle": True})
    assert c.sent[1] == {"query": "Video Games Pretty Songs", "media_type": "playlist", "shuffle": True,
                         "candidates": tools.MAX_CANDIDATES}
    assert out == "[Music playing: City Ruins by Keiichi Okabe on the Kitchen speaker, shuffled]"
    assert agents._terminal_speech(out, tool="play_music") == \
        "Now playing City Ruins by Keiichi Okabe on the Kitchen speaker, shuffled."


@pytest.mark.asyncio
async def test_shuffle_omitted_or_false_is_not_sent():
    c = _Client(shuffle_reported=False)
    out = await tools._tool_play_music(c, {"query": "jazz", "shuffle": False})
    assert c.sent[1] == {"query": "jazz", "candidates": tools.MAX_CANDIDATES}
    assert "shuffled" not in out


@pytest.mark.asyncio
async def test_spoken_state_comes_from_the_player_not_the_request():
    # Asked to shuffle, but the player did not take it: the reply must not claim it did.
    c = _Client(shuffle_reported=False)
    out = await tools._tool_play_music(c, {"query": "jazz", "shuffle": True})
    assert c.sent[1] == {"query": "jazz", "shuffle": True, "candidates": tools.MAX_CANDIDATES}
    assert "shuffled" not in out


def test_narration_says_shuffling():
    assert agents._tool_narration("play_music", {"query": "X", "shuffle": True}) == "shuffling X"
    assert agents._tool_narration("play_music", {"query": "X"}) == "putting on X"


# ── Pandora station sentence (2026-10-21) ───────────────────────────────────

@pytest.mark.asyncio
async def test_new_pandora_station_is_announced_by_name():
    c = _Client(shuffle_reported=True, station={"name": "Orbital Radio", "created": True})
    out = await tools._tool_play_music(c, {"query": "Orbital radio", "media_type": "radio"})
    assert agents._terminal_speech(out, tool="play_music") == (
        "Made a new Pandora station, Orbital Radio. "
        "Now playing City Ruins by Keiichi Okabe on the Kitchen speaker.")


@pytest.mark.asyncio
async def test_existing_pandora_station_is_named_and_not_called_new():
    c = _Client(shuffle_reported=True, station={"name": "Santana Radio", "created": False})
    out = await tools._tool_play_music(c, {"query": "Santana radio", "media_type": "radio"})
    assert agents._terminal_speech(out, tool="play_music") == (
        "Playing your Pandora station, Santana Radio. "
        "Now playing City Ruins by Keiichi Okabe on the Kitchen speaker.")
