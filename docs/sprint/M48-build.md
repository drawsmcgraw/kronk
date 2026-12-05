# M48 build report

Build agent, 2026-12-05. Handoff line: a calendar question about the magic
mirror reaches devops, and devops reads the mirror's config in one read,
with its secrets masked.

**Status: stopped at job 6.** After the description change, the incident
sentence reached `ask_devops` 2 of 5 on dev, below the 4-of-5 gate in the
rulings. Per the brief, the build stops and reports here; no routing rule
was added. The masking and cap work is complete and passes. Both parts are
committed separately so either can be reverted alone:

- `cf1e3db` M48: /ops/exec masks secrets in its output and says when it cuts
- `7951860` M48: ask_devops's description names the mirror's config.js (misses the gate)

Neither commit's subject starts with the handoff line, because the item
did not meet it.

## What changed

**tool_service**

- `tool_service/ops.py:1455` holds the block comment for masking and the cap:
  what is masked, in what order, and that it is best-effort.
- `ops.mask_secrets` (`:1511`) returns `(masked text, count)`. It has three patterns:
  1. **The value of a secret-named key.** A key counts as secret when,
     with case ignored and `_`/`-` dropped, it contains a word in
     `_SECRET_KEY_WORDS` (`:1482`: apikey, password, passwd, token,
     secret, appid, credential) or is exactly `key`. The key can be bare
     or quoted (`'` `"` `` ` ``). The value can be quoted, backticked or
     bare, in `key: value`, `key=value` or JSON form. A bare value ends at
     whitespace, a quote, `&`, `,`, `;`, `(`, `)`, `{`, `}` or `#`. A value
     that opens an object or array (`credentials: {`) is left alone, and
     the keys inside it are checked one by one.

     This pattern is a scan, not `re.sub`. A key that is not a secret
     (`url:`) must not consume its value, or a secret inside it (`?token=`)
     would never be examined. The key and the value are matched
     separately, so a key that is not a secret costs only its own length.
     A first version matched them together, and `a:a:a:…` over 200,000
     characters took 25 s (quadratic). It now takes 0.16 s, and a test
     guards it. Quoted values are bounded at 4,096 characters, so a quoted
     value longer than that is left unmasked.
  2. **URL userinfo**, shown as `user:[masked]@host`.
  3. **`private-[A-Za-z0-9]+`** anywhere in the output.

  No pattern is anchored to a line start. Host names, calendar ids and
  `client_id` stay visible. A value that is already `"[masked]"` is not
  counted again.
- `ops.cap_output` (`:1554`), with `OUTPUT_CAP = 20_000` (`:1478`). Over the
  cap, the output is cut at the last newline before it, and a mark
  follows:
  `[output cut: showing lines 1-333 of 3000 (19,980 of 180,000 characters). Read the rest with a narrower command: 'head -n N FILE | tail -n M' for a line range, 'tail -n N FILE' for the end, 'grep -n -A N PATTERN FILE' around a match, 'journalctl -n N' for fewer log lines.]`
  If there is no newline before the cap, the mark reads "part of line 1
  of N".
- `ops.audit_exec` (`:1605`) takes `masked`. The field is written only when
  it is given (a command that ran), so refusals and `http_check`'s audit
  lines keep their pinned field set (`tests/test_http_check.py:304`).
- `tool_service/main.py:1137`: `/ops/exec` masks the raw output first. The
  audit line, the transport-failure log line and the 502 detail all read
  the masked text. `out_len` stays the raw length. `:1154` applies the cap
  to the masked text.

**orchestrator**

- `orchestrator/agents.py:384`: `ask_devops`'s description now reads "…read-only
  checks on the magic mirror (uptime, status, logs, its config.js and
  module settings such as the calendar), never updating or upgrading it:
  that is ask_home…". The comment above it records the measurement below.
  `routing_hint`, devops' own tool descriptions and its system prompt are
  unchanged.

**Tests**

- `tests/test_ops_output.py`: 59 tests.
  - The `config.js` fixture's 8 values are masked: 3 iCal tokens,
    `apikey` ×2, `key` ×2 and `client_secret`.
  - Calendar ids, hosts and `client_id` are kept.
  - Masking is idempotent.
  - 30 single forms each mask exactly one value, among them a git diff
    `+`/`-` line, two journalctl lines (one a calendar fetch error with
    the iCal URL), a query string with each terminator, a secret inside a
    non-secret key's URL, and userinfo.
  - 14 texts with nothing to mask come back unchanged: uptime, ps, git
    log, df, a public iCal URL, `credentials: {`, `apiKey: ""`,
    `token == null`, ssh `git@host:`, `client_id`, "keyboard:" and others.
  - Cap tests:
    - under the cap, output comes back unchanged;
    - over the cap, it is cut at a line, the mark carries the totals and
      the four reads, and the shown text plus the rest equals the
      original;
    - a single line over the cap says so.
  - Route tests:
    - `config.js` comes back whole and masked, with no mark, and the audit
      line has `masked: 8`;
    - 3,000 journal lines get the mark;
    - an iCal token straddling character 20,000 shows no part of itself;
    - rc 255 has its log line and its 502 detail masked (3 values);
    - a refused command's audit line has no `masked` field.
  - 3 hostile-input timing tests (bound 3 s).
- Fixture: `tests/fixtures/m48/config.js`, 18,789 bytes and 470 lines,
  where the real file is 18,198 bytes and 481 lines. It follows the real
  file's module mix and uses the key names from the rulings (`apikey` ×2,
  one a 50-character double-quoted string in `MMM-OpenWeatherMapForecast`;
  `key` ×2; `credentials` holding `client_id`/`client_secret`; three
  private iCal URLs). Every value is fake.
- `tests/test_m21_pins.py:69` and `:238`: the fixtures are not regenerated.
  `_pre_m48_tools` puts the old `ask_devops` clause back before comparing
  menus and the pipeline tool hashes, and fails if the description
  changed in any other way, the same way the M43 delta is handled.

**Docs:** `docs/plans/MAGICMIRROR_PLAN.md:79` covers the cap, the mark and
the masking, says masking is best-effort, and points to the tests. `:111`
covers the description change and its gate result.
`docs/features/messy-transcript-gate.md` is untouched.

## Criterion 2: dev, `/dev/api/chat`, one user message each, fresh conversation

Calls were read from the orchestrator-dev `kronk.events` lines in each
request's window. Every window held exactly one request id. The harness
is in this session's scratchpad (not in the repo).

| Sentence | n | `ask_devops` before | `ask_devops` after | devops `remote_exec` before → after |
|---|---|---|---|---|
| Check the magic mirror. It's not showing the 'family' calendar from my account on the calendar widget | 5 | 0 (ask_home 5) | **2** (ask_home 3) | 0 → 2 |
| Check the calendar config on the magic mirror. The family calendar is missing. | 5 | 0 (ask_home 4, ask_assistant 1) | 5 | 0 → 5 |
| The magic mirror calendar is missing a calendar. Can you check its config? | 5 | 2 (ask_assistant 3) | 5 | 2 → 5 |
| Can you read the magic mirror's config file? I want to see which calendars it shows. | 5 | 5 | 5 | 2 → 5 |
| Check the magic mirror. It seems frozen. | 2 | 1 (plus ask_home 2) | 2 | 1 → 2 |
| What's the uptime on the magic mirror? And what's the weather tomorrow? | 2 | 2 | 2 | 2 → 2 |
| please upgrade the mirror to the latest version | 10 | 0, ask_home 10 | 0, ask_home 10 | — |

- **All four calendar sentences routed `messy` → coordinator**, before and
  after, as did the two ops sentences. The upgrade sentence logged no
  `route_shortcut` and went to the coordinator.
- **Every devops reply after the change** said it could not reach host
  `magicmirror` (dev has no key). None was a privacy refusal.
- **The three `ask_home` replies to the incident sentence after the
  change** each refused, in variants of "I cannot check the specific
  configuration of the calendar widget. … I can only update the
  MagicMirror…". Run 1, verbatim: "I cannot directly troubleshoot the
  calendar widget configuration. I can update the MagicMirror software,
  which"
- **On "read the config file" before the change**, devops was reached 5
  of 5 but asked for the path 3 of 5 ("I need the specific file path to
  the magic mirror's configuration file to read it."). After the change
  it called `remote_exec` 5 of 5. Naming `config.js` on the menu
  evidently reaches the query the coordinator writes.
- **Upgrade sentence:** after the change, home called `update_magicmirror`
  10 of 10 and got the pinned refusal ("To update the magic mirror, say
  "update the magic mirror"."). Before the change, run 3 called no tool
  and answered "I will update the MagicMirror to the latest version. A
  full backup will happen automatically first, and the up…". That is a
  claim of an action that never ran. It predates this change, and nothing
  was sent to tool_service (no `update_magicmirror` call). I am noting it,
  not chasing it.

## Token count and prefill

- **Token count**, on the gemma server's `/tokenize` (gemma-4-E4B, n_ctx
  32768, 4 slots, read-only):

  | What was counted | Tokens |
  |---|---|
  | Fixture, raw | 6,190 |
  | Fixture, masked | 6,039 |
  | Masked fixture as the tool result devops sees (the `[remote_exec on magicmirror: …]` header plus output) | **6,067** |

  That works out to 3.08 characters a token.
- **Prefill** was not measured as its own run. On dev, devops cannot
  reach the Pi, so no dev request puts the config in context, and I did
  not send a synthetic completion to the shared llama server. The rate
  comes from the server's own `prompt eval time` journal lines over the
  last three days: the median is 3,404 tokens/s across 93 requests of
  1,500–4,000 new tokens, and the single request over 4,000 tokens ran
  4,025 tokens in 1,179 ms (3,414 tokens/s). At that rate a full
  `config.js` read costs about **1.8 s** of prefill. Three full-size
  reads (the round budget) come to about 18k tokens, inside 32,768.

## Suite

`./scripts/run_tests.sh` on the final tree: `9131 passed, 3 skipped, 64
xfailed, 6 warnings in 232.98s`. The dev pair was rebuilt from the final
tree. In `tool_service-dev`, `/ops/exec` answers 404 (unknown host), as
expected without the mirror key.

## Unsettled: for the coordinator

1. **The incident sentence misses the gate (2 of 5).** It has no
   "config" in it. "Calendar widget" plus "from my account" still pulls
   toward `ask_home`, whose description names the magic mirror ("updating
   or upgrading the magic mirror"). Three ways forward, none of them
   tried here, because each is a new variable or needs Drew:
   - widen the `ask_devops` wording again (for example "why a module
     shows or misses something"), as a second single-variable step;
   - narrow home's description so the mirror clause reads as update-only.
     That is the M4-fix1 area, and that history shows it is sensitive;
   - the review's guarded routing rule. It needs Drew's sign-off on the
     stopping rule (one capture).
2. **Whether to keep `7951860`.** It is a clear gain on the three
   calendar sentences and on the read-config path (`remote_exec` 2 → 5),
   with no change on the upgrade sentence, but it does not meet the item.
   Reverting it does not touch `cf1e3db`.
3. **Criterion 3 (voice replay against `m46-post`) was not run.** It is
   the test agent's, and the build stopped first.
4. **Seen in passing, not mine:** orchestrator-dev logs at startup that
   `config/prompts/music.md` is missing from the dev live config, so the
   built-in default is in effect. That predates this build.
