"""Work item M48: what /ops/exec returns. Secrets in command output are
masked before they leave tool_service (ops.mask_secrets), and output over
the cap is cut at a line with a mark that says so (ops.cap_output).

Every value in these fixtures is fake. tests/fixtures/m48/config.js is
shaped like the mirror's config.js (about its size, the same modules and
the secret-bearing key names the coordinator read off the real file:
`apikey` twice, `key` twice, a `credentials` block with `client_id` and
`client_secret`, three Google private iCal addresses)."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import tool_service.ops as ops

CONFIG_JS = (Path(__file__).parent / "fixtures" / "m48" / "config.js").read_text()

# The fake values in the fixture, none of which may survive masking.
FAKE_SECRETS = [
    "0f1e2d3c4b5a69788796a5b4c3d2e1f0",
    "aaaabbbbccccddddeeeeffff00001111",
    "22223333444455556666777788889999",
    "FAKEfakeFAKEfakeFAKEfakeFAKEfakeFAKEfake0123456789",
    "fake0000000000000000000000000000",
    "FAKE-fakeFAKEfakeFAKEfake00",
    "FAKEsunpowerKEY0000",
    "AIzaFAKEfakeFAKEfakeFAKEfakeFAKEfake00",
]


# ── masking: the mirror's config ──────────────────────────────────────────────

def test_config_js_fixture_is_mirror_sized():
    # The real file was 18,198 bytes and 481 lines (M48 criteria); the
    # fixture stands in for it in the cap and token measurements.
    assert 17_000 < len(CONFIG_JS) < ops.OUTPUT_CAP
    assert 400 < CONFIG_JS.count("\n") < 560


def test_config_js_secrets_are_masked():
    out, n = ops.mask_secrets(CONFIG_JS)
    assert n == 8      # 3 iCal tokens, 2 apikey, 2 key, client_secret
    for v in FAKE_SECRETS:
        assert v in CONFIG_JS and v not in out
    assert out.count("private-[masked]") == 3
    assert out.count('apikey: "[masked]"') == 2
    assert out.count('\tkey: "[masked]"') == 2
    assert 'client_secret: "[masked]"' in out


def test_config_js_keeps_what_the_diagnosis_needs():
    out, _ = ops.mask_secrets(CONFIG_JS)
    # calendar ids, hosts, names, the credentials block's shape, client_id
    for keep in ("fakegroupa0001%40group.calendar.google.com",
                 "calendar.google.com/calendar/ical/fake.person%40example.com/",
                 'name: "group-a"', 'host: "pvs.example.invalid"',
                 "credentials: {", "client_id: \"000000000000-fakefake",
                 'module: "calendar"', "maximumEntries: 12"):
        assert keep in out, keep
    assert out.count("\n") == CONFIG_JS.count("\n")


def test_masking_is_idempotent():
    once, _ = ops.mask_secrets(CONFIG_JS)
    twice, n = ops.mask_secrets(once)
    assert twice == once and n == 0


# ── masking: each form ────────────────────────────────────────────────────────

MASKED_FORMS = [
    # key: "value" / 'value' / `value`, bare key
    ('apiKey: "abc123"',                       'apiKey: "[masked]"'),
    ("apiKey: 'abc123'",                       "apiKey: '[masked]'"),
    ("apiKey: `abc123`",                       "apiKey: `[masked]`"),
    # quoted keys, JSON
    ('"apiKey": "abc123"',                     '"apiKey": "[masked]"'),
    ("'password': 'pw'",                       "'password': '[masked]'"),
    ("`token`: `t0k`",                         "`token`: `[masked]`"),
    ('{"client_secret":"s3c","id":"x"}',       '{"client_secret":"[masked]","id":"x"}'),
    # bare values, YAML and env style
    ("password: hunter2",                      "password: [masked]"),
    ("API_KEY=abc123",                         "API_KEY=[masked]"),
    ("passwd = hunter2",                       "passwd = [masked]"),
    ('DB_PASSWORD="pw"',                       'DB_PASSWORD="[masked]"'),
    # key words: case ignored, _ and - dropped, contained; exactly "key"
    ("api-key: abc",                           "api-key: [masked]"),
    ("APPID=abc",                              "APPID=[masked]"),
    ("accessToken: 'abc'",                     "accessToken: '[masked]'"),
    ("GOOGLE_CREDENTIALS=abc",                 "GOOGLE_CREDENTIALS=[masked]"),
    ('key: "abc"',                             'key: "[masked]"'),
    # query strings: the value ends at & whitespace quote , ; ) } #
    ("https://api.example.invalid/data?appid=abc&units=imperial",
     "https://api.example.invalid/data?appid=[masked]&units=imperial"),
    ("https://maps.example.invalid/x?key=AIzaFAKE#top",
     "https://maps.example.invalid/x?key=[masked]#top"),
    ("fetch(token=abc) done",                  "fetch(token=[masked]) done"),
    ("{token=abc}",                            "{token=[masked]}"),
    ("token=abc;next",                         "token=[masked];next"),
    ("token=abc,next",                         "token=[masked],next"),
    # a secret inside a value whose key is not a secret
    ('url: "https://x.invalid/?token=abc&a=1"', 'url: "https://x.invalid/?token=[masked]&a=1"'),
    # userinfo
    ("https://pi:hunter2@host.invalid/repo.git", "https://pi:[masked]@host.invalid/repo.git"),
    ("mongodb://:pw@db.invalid",               "mongodb://:[masked]@db.invalid"),
    # the iCal token, anywhere
    ("GET /calendar/ical/x%40example.com/private-abc123DEF/basic.ics 404",
     "GET /calendar/ical/x%40example.com/private-[masked]/basic.ics 404"),
    # a git diff line and a journalctl line: nothing is anchored to a line start
    ('+    apiKey: "abc123",',                 '+    apiKey: "[masked]",'),
    ('-\t\t\t\tkey: "old",',                   '-\t\t\t\tkey: "[masked]",'),
    ("Dec 05 10:01:02 mirror node[812]: [ERROR] fetch failed: token=deadbeef user=pi",
     "Dec 05 10:01:02 mirror node[812]: [ERROR] fetch failed: token=[masked] user=pi"),
    ("Dec 05 10:01:03 mirror node[812]: Calendar Error. Could not fetch calendar: "
     "https://calendar.google.com/calendar/ical/a%40b.com/private-0f1e2d/basic.ics",
     "Dec 05 10:01:03 mirror node[812]: Calendar Error. Could not fetch calendar: "
     "https://calendar.google.com/calendar/ical/a%40b.com/private-[masked]/basic.ics"),
]


@pytest.mark.parametrize("given,want", MASKED_FORMS)
def test_each_form_is_masked(given, want):
    out, n = ops.mask_secrets(given)
    assert out == want
    assert n == 1


NOTHING_TO_MASK = [
    "",
    " 19:02:11 up 3 days,  4:12,  1 user,  load average: 0.31, 0.22, 0.18",
    "pi         812  2.1  9.8 512340 98112 ?  Sl   Dec04  31:02 node serveronly",
    "4f2a9c1 Merge pull request #3412 from MagicMirrorOrg/develop",
    "Filesystem      Size  Used Avail Use% Mounted on\n/dev/root        29G  9.1G   19G  33% /",
    'module: "calendar",\n\t\t\theader: "Family Calendar",\n\t\t\tposition: "top_left",',
    'url: "https://calendar.google.com/calendar/ical/x%40example.com/public/basic.ics"',
    "credentials: {",
    "  credentials:\n    client_id: abc",
    'apiKey: ""',                              # empty: nothing to hide
    "if (token == null) { return; }",          # a comparison, not a value
    "ssh git@github.com:org/repo.git and pi@mirror",
    "client_id: \"000-fake.apps.googleusercontent.com\"",
    "The keyboard: works. A key point = this.",
]


@pytest.mark.parametrize("text", NOTHING_TO_MASK)
def test_text_with_nothing_to_mask_is_unchanged(text):
    assert ops.mask_secrets(text) == (text, 0)


# ── the cap and its mark ──────────────────────────────────────────────────────

def _lines(n, width=60):
    return "".join(f"{i:05d} " + "x" * (width - 7) + "\n" for i in range(1, n + 1))


def test_output_under_the_cap_is_unchanged():
    text = _lines(10)
    assert ops.cap_output(text) == (text, False)
    assert ops.cap_output(CONFIG_JS) == (CONFIG_JS, False)


def test_output_over_the_cap_is_cut_at_a_line_with_the_totals():
    text = _lines(500)                      # 60 chars a line, 30,000 in all
    out, cut = ops.cap_output(text)
    assert cut
    shown, mark = out.rsplit("\n", 1)[0] + "\n", out.rsplit("\n", 1)[1]
    # 333 whole lines fit in 20,000 characters (333 * 60 = 19,980)
    assert shown == "".join(text.splitlines(keepends=True)[:333])
    assert mark.startswith("[output cut: showing lines 1-333 of 500 "
                           "(19,980 of 30,000 characters).")
    for read in ("head -n N FILE | tail -n M", "tail -n N FILE",
                 "grep -n -A N PATTERN FILE", "journalctl -n N"):
        assert read in mark
    # the next read starts exactly where the shown text stops
    rest = "".join(text.splitlines(keepends=True)[333:])
    assert shown + rest == text


def test_a_single_line_over_the_cap_says_so():
    out, cut = ops.cap_output("y" * 25_000)
    assert cut
    assert out.startswith("y" * 20_000 + "\n[output cut: showing part of line 1 of 1 "
                          "(20,000 of 25,000 characters).")


# ── /ops/exec ─────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    import tool_service.main as main_mod
    monkeypatch.setattr(main_mod.ops, "OPS_AUDIT_LOG", tmp_path / "audit.log")
    monkeypatch.setattr(main_mod.ops, "OPS_HOSTS_FILE", tmp_path / "nohosts.json")
    monkeypatch.setenv("MM_SSH_TARGET", "pi@mirror")
    monkeypatch.setenv("MM_SSH_KEY", str(tmp_path / "key"))
    (tmp_path / "key").write_text("k")
    return TestClient(main_mod.app)


def _fake_output(monkeypatch, rc, text):
    import tool_service.main as main_mod

    async def fake_run(cmd, timeout_s):
        return rc, text
    monkeypatch.setattr(main_mod, "_run", fake_run)


def _audit(tmp_path):
    return [json.loads(l) for l in (tmp_path / "audit.log").read_text().splitlines()]


def test_route_returns_config_js_whole_and_masked(client, monkeypatch, tmp_path):
    _fake_output(monkeypatch, 0, CONFIG_JS)
    r = client.post("/ops/exec", json={"host": "magicmirror",
                                       "command": "cat /home/pi/MagicMirror/config/config.js"})
    assert r.status_code == 200
    out = r.json()["output"]
    assert out == ops.mask_secrets(CONFIG_JS)[0]          # one read, no mark
    assert "[output cut" not in out
    assert not any(v in out for v in FAKE_SECRETS)
    (line,) = _audit(tmp_path)
    assert line["masked"] == 8 and line["out_len"] == len(CONFIG_JS)


def test_route_cuts_long_output_with_the_mark(client, monkeypatch, tmp_path):
    _fake_output(monkeypatch, 0, _lines(3000))
    r = client.post("/ops/exec", json={"host": "magicmirror",
                                       "command": "journalctl --user -n 3000"})
    out = r.json()["output"]
    assert "[output cut: showing lines 1-333 of 3000 (19,980 of 180,000 characters)." in out
    assert len(out) < ops.OUTPUT_CAP + 400
    assert _audit(tmp_path)[0]["masked"] == 0


def test_a_token_straddling_the_cap_shows_no_part_of_it(client, monkeypatch):
    # The iCal token starts before character 20,000 and ends after it. Cut
    # first and it would show half unmasked; masked first, none of it shows.
    token = "TOKENfake" * 8
    text = (_lines(332) + "GET https://x.invalid/private-" + token + "/basic.ics\n"
            + _lines(100))
    assert text.index(token) < ops.OUTPUT_CAP < text.index(token) + len(token)
    _fake_output(monkeypatch, 0, text)
    out = client.post("/ops/exec", json={"host": "magicmirror",
                                         "command": "cat /home/pi/x.log"}).json()["output"]
    assert "TOKENfake" not in out
    assert "private-[masked]/basic.ics" in out


def test_error_paths_are_masked(client, monkeypatch, tmp_path, caplog):
    # rc 255 (ssh transport failure): the logged slice and the 502 detail
    # both carry output.
    _fake_output(monkeypatch, 255, "debug1: https://pi:hunter2@host.invalid\n"
                                   "fetch failed token=deadbeef private-abc123")
    with caplog.at_level("ERROR"):
        r = client.post("/ops/exec", json={"host": "magicmirror", "command": "uptime"})
    assert r.status_code == 502
    detail = r.json()["detail"]
    assert detail == "could not reach magicmirror: fetch failed token=[masked] private-[masked]"
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "transport failure" in logged
    for v in ("hunter2", "deadbeef", "abc123"):
        assert v not in logged and v not in detail
    assert _audit(tmp_path)[0]["masked"] == 3


def test_a_refused_command_audit_line_carries_no_mask_count(client, tmp_path):
    client.post("/ops/exec", json={"host": "magicmirror", "command": "sudo reboot"})
    (line,) = _audit(tmp_path)
    assert line["allowed"] is False and "masked" not in line


@pytest.mark.parametrize("text", [
    "a:" * 100_000,              # every key not a secret, every value to the line end
    'token:"' * 30_000,          # unclosed quotes after secret keys
    "a" * 200_000 + ":x",        # one long word
])
def test_masking_stays_linear_on_hostile_output(text):
    # A quadratic scan took 25 s on the first input (build, M48); output
    # is whatever the host prints, so it must not stall the route.
    import time
    t = time.monotonic()
    ops.mask_secrets(text)
    assert time.monotonic() - t < 3
