"""What /music's resolver may read: Music Assistant through ma_read, read
commands only (sprint M11, criterion 10). The M11 decision order's reads
and its model question retired in M61."""
import asyncio
import sqlite3
from unittest.mock import patch

import pytest

import tool_service.main as ts
from tool_service import taste

pytestmark = pytest.mark.usefixtures("no_network")


# ── reads only ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("command", ["music/favorites/set_item", "player_queues/play_media",
                                     "players/cmd/play", "player_queues/shuffle", "config/providers/save"])
def test_ma_read_refuses_anything_but_a_read(command):
    sent = []

    async def fake(cmd, _timeout=20, **a):
        sent.append(cmd)
    with patch.object(ts, "ma_command", new=fake):
        with pytest.raises(ts.MAError, match="not a read command"):
            asyncio.run(ts.ma_read(command, item="x"))
    assert sent == []


def test_the_read_set_is_the_one_the_snapshot_tests_use():
    from tests import music_snapshot
    assert ts.MA_READ_COMMANDS == music_snapshot.READ_COMMANDS


def test_the_resolvers_reads_go_through_ma_read():
    """Search, library listing and station lookup: a write slipped into any
    of them would be refused, not sent."""
    seen = []

    async def fake_read(cmd, _timeout=20, **a):
        seen.append(cmd)
        return {} if cmd == "music/search" else []
    with patch.object(ts, "ma_read", new=fake_read):
        asyncio.run(ts._search_each("x", ["album", "track"], 5))
        asyncio.run(ts._library_items("radio"))
        asyncio.run(ts._pandora_station("x"))
    assert seen == ["music/search", "music/search", "music/radios/library_items", "music/item_by_name"]


def test_db_readonly_never_creates_a_file(tmp_path):
    missing = tmp_path / "none.db"
    with pytest.raises(sqlite3.Error):
        taste.db_readonly(missing)
    assert not missing.exists()
