# M48 design review

Reviewer: design review agent, 2026-12-05. Read: `docs/sprint/M48-criteria.md`,
`orchestrator/routing.py`, `orchestrator/transcript_gate.py`,
`docs/features/messy-transcript-gate.md`, `docs/features/direct-dispatch.md`,
the devops `AgentConfig`, `remote_exec`, `/ops/exec`, `tool_service/ops.py`,
`docs/plans/MAGICMIRROR_PLAN.md`, the routing, gate and ops tests, the voice
corpus and `tests/fixtures/routing_pin.jsonl`. No code changed.

## Measurements taken for this review

**Dev shim, 7 requests** (`/dev/api/chat`, dev built 2026-12-04, routing
unchanged since; every one routed `messy` → coordinator):

| Sentence | Coordinator delegated to | Devops ran `remote_exec` |
|---|---|---|
| Check the magic mirror. It seems frozen. | ask_devops | yes (2 calls) |
| What's the uptime on the magic mirror? And what's the weather tomorrow? | ask_devops, and answered the weather from context | yes |
| Can you read the magic mirror's config file? I want to see which calendars it shows. | ask_devops | yes |
| Check the calendar config on the magic mirror. The family calendar is missing. (×2) | ask_home ×2 | no; "I do not have a tool…" |
| The incident sentence | ask_home | no; "does not allow me to troubleshoot…" |
| The magic mirror calendar is missing a calendar. Can you check its config? | ask_assistant (get_kronk_context) | no; invented a `work.json` story |

Messy mirror requests reach devops today when they read as ops (3 of 3).
They fail when "calendar" is in them (0 of 4). The coordinator's premise
check (0 of 5 on the incident sentence) holds, but the failure is narrower
than "messy blocks the mirror". "Calendar" plus "magic mirror" pulls toward
`ask_home`, whose description names the mirror (`orchestrator/agents.py:307`).
`ask_devops` lists only "(uptime, status, logs)" (`agents.py:373`).

**Captured data.** `voice_runs.db`: 222 runs with text, 0 name the magic
mirror. The production orchestrator log restarted at 18:59 today and holds no
earlier routing events. The captured evidence is the one chat-UI request,
`eda25565`.

**Routing pin.** 12 of the 7880 rows in `tests/fixtures/routing_pin.jsonl`
are messy and name the mirror. 4 hold the update sentence and stay put. The
8 that move to devops are "Restart the magic mirror." with tails (7 rows)
and "Can you check the software on the magic mirror? Specifically, if the
weather module was updated?". Clean "restart the magicmirror" is already
`mm_ops` (`tests/test_routing_shortcuts.py:111`), so the move is consistent.
The voice corpus has no messy mirror row, so criterion 3 (the voice replay)
cannot see this change.

**Devops model.** gemma-4-E4B, `--ctx-size 32768`, 4 slots (`/props`
`total_slots: 4`); devops `max_rounds` 3 (`config/tuning.yaml:17`).

## 1. Criteria that cannot be checked as written, or contradict

1. **The stopping rule.** `routing.py:300-302`, `tests/test_routing_pin.py:19`
   and the brief's own guard rail require captured data that shows the same
   failure several times before a new rule is added. The data is one
   capture. *Change:* cite Drew's sign-off for this rule in Decisions, or take
   the design in section 4.
2. **"Whole" against the 8000 cap.** The handoff line (`M48-criteria.md:8`)
   says devops reads the config whole. Scope 2 leaves the cap open. The
   promotion check (`:135`) expects `cat config.js` to show the truncation
   mark, so it assumes the cap stays at 8000 and the file is cut. These
   cannot all hold. *Change:* rule the cap (section 2, item 10). If it
   rises, promotion checks for no mark on `config.js` and checks the mark
   with `journalctl -n 2000` or similar.
3. **"Shaped like the Sunpower block"** (`:76`). The build cannot see
   `config.js` (dev has no key, `docker-compose.yml:351`) and the criteria
   do not name the block's keys. *Change:* list the secret-bearing key names
   and value forms in the real `config.js`, names only and no values, so the
   fixture matches. Do the same for any `?key=`, `appid=` or `token=` in
   module URLs.
4. **M14's own tests assert the opposite.** `tests/test_transcript_gate.py:316`
   (`test_a_messy_transcript_skips_every_fast_path[mm_ops]`) requires messy
   "Restart the magic mirror" → coordinator. `:288`, `:291` and `:296` pin
   the rule order, that only `messy` carries `detail`, and the count of 17.
   *Change:* name these as deliberate changes in scope 4, so the test agent
   does not count them as regressions. The routing pin fixture and its
   frozen copies move in the same commit (`test_routing_pin.py:19-21`).
5. **"Not the update"** for "Update the magic mirror. Thanks." This is
   checkable only at `decide` (rule `messy`, `direct` None). The coordinator
   can still run the update through `ask_home`, because `origin.said` holds
   the sentence (`direct-dispatch.md`, the M4b pin). *Change:* write "routes
   `messy`, no direct call".

## 2. Cases the scope leaves undecided

1. **Mirror plus another task.** Measured: "What's the uptime on the magic
   mirror? And what's the weather tomorrow?" is answered in full today. Under
   scope 1 it goes to devops, which has only `remote_exec` and `http_check`
   (`agents.py:386`), and the weather half is lost. The same happens with
   "Check the magic mirror's uptime. Then play some jazz." and with "…Add milk
   to the shopping list." This is a regression on a request that works.
   *Cheapest guard:* split on `transcript_gate.ends_sentence`, run each
   sentence through `decide`, and take the new rule only when every sentence
   lands on `mm_ops` or `default`. A whole-text check of the behind-gate
   matchers misses the anchored rules mid-text ("…Then play some jazz." matches
   no rule as a whole). The guard still sends "…Add milk to the shopping
   list." to devops, because that request has no fast path. Accept that, or
   take section 4.
2. **Trailing speech after a mirror question** ("Is the magic mirror up?
   Okay, that's it."): devops gets the whole text. That's fine; it ignores
   the tail. Put one in the tests.
3. **Rules ahead of the gate** keep precedence. `lead_in`, `talkie_explicit`,
   `direct_override`, `music_url` and `url` all fire before a rule placed just
   ahead of `messy`. "Ask Kronk to check the magic mirror. Thanks." stays
   `lead_in`. *Change:* say so in scope 1, with one test.
4. **Spacing.** `_MM_RE` (`routing.py:136`) takes "magicmirror" and
   "Magic Mirror's". It does not take "magic-mirror", "MagicMirror²" (the
   project's own name; `²` is a word character, so `\b` fails) or
   "MagicMirror2". Clean routing misses these too. *Change:* leave `_MM_RE`
   alone (no widening without data) and state that these stay `messy`/`default`.
5. **The meta the new rule logs.** Give it `detail=lambda m: m.as_dict()` on
   the `messy()` result, so `route_shortcut` and the span carry the same
   `messy_*` fields (`routing.py:489-491`, `:507-509`). Name it `mm_ops_messy`,
   or similar, so `rule` tells the two apart. The M14 threshold query keys on
   `span.kronk.rule = "messy"` (`messy-transcript-gate.md`, "Replacing them
   from M12", step 2) and would drop these. Change it to
   `span.kronk.messy_reason != nil`. Nothing outside the tests and docs reads
   `"messy"` by name (grep).
6. **Masking forms the scope misses:**
   - JSON quotes the key: `"apiKey": "x"`. `key: "value"` with a bare key
     misses it. Allow an optional quote around the key.
   - YAML and env-style bare values: `password: hunter2`, `API_KEY=abc`. Add
     the bare `key: value` form.
   - JS backticks: `` apiKey: `x` ``.
   - Query strings: `?appid=abc&units=imperial`. The `key=value` value must
     end at `&`, whitespace, a quote, `,`, `;`, `)`, `}` or `#`, or the mask
     eats the rest of the URL, host included.
   - Key matching: "named like" needs a definition. Recommend: the key
     contains one of the listed words, case-insensitive, and `_` or `-`
     counts as nothing. That over-masks `tokenUrl`; accept it. Bare `key` is
     not in the list, so Google's `?key=AIza…` passes. Decide whether to add
     `key` in the query-string form only.
   - Userinfo: say what stays. Recommend `user:[masked]@host`.
   - iCal: define the token as `private-[A-Za-z0-9]+` and match it anywhere,
     not only inside a quoted string. MagicMirror's calendar module logs the
     full URL on a fetch error, so the token shows up in `journalctl` and
     `pm2 logs` output as well as `config.js`.
7. **git diff and journalctl.** The patterns must not be anchored to line
   start (`+    apiKey: "x",` in a diff, `token=` in a log line). One fixture
   of each.
8. **Mask before the cut.** Otherwise a token that straddles the cap shows
   half unmasked, because a length-bound pattern no longer matches it. The
   totals in the mark are of the masked text. Cut at the last newline before
   the cap, and report lines shown and total lines, so `head -n N | tail -n M`
   is exact. Name `tail -n` and `journalctl -n` in the mark too, not only the
   file reads.
9. **Masked text the model greps for.** `grep '[masked]'` passes the
   classifier when quoted and matches as a character class: noise, not a
   leak. Real leak paths remain: `cut -c` on the token's columns,
   `tr -d '-'`, and `head -c`. All are allowlisted (`ops.py:1256`, `:1260`,
   `:1245`). *Change:* the docs state masking is best-effort on output, the
   same width as Drew's 2026-11-16 ruling (`ops.py:91-93`), not a guarantee.
   Also mask the two error paths that carry output, `main.py:1146` (logged
   `text[:300]`) and the 502 detail.
10. **The cap.** `config.js` is 18,198 bytes. At 8000, devops needs 3 reads,
    which is its whole round budget, to see it once. **Ruling: 20,000
    characters.** `config.js` then comes back in one read with room to grow.
    Three such reads are about 60,000 characters, about 19k tokens at roughly
    3.2 characters a token, inside 32,768 with the system prompt. The build
    measures one `config.js`-sized fixture with the llama-server `/tokenize`
    endpoint and records the count. The mark stays for anything longer.
    Latency: about 6k tokens of prefill per full read. State it in the
    latency section, because a voice mirror request now pays it.

## 3. Does it move requests that work today

Yes. Evidence: the dev table above (3 of 3 non-calendar messy mirror requests
reach devops today, and one is mixed with weather, answered in full), plus
the 8 pin rows. The 8 pin rows move harmlessly. The mixed-task requests
regress. The cheapest guard is the per-sentence check in section 2, item 1.
Add the uptime-plus-weather sentence to the scope 4 tests as "→ coordinator".
The voice replay (criterion 3) cannot show this: no corpus row is a messy
mirror request. *Change:* add the incident sentence and the mixed-task
sentence to the routing pin, and to `tests/voice_corpus.jsonl` if the coordinator
wants the replay to see them.

## 4. A simpler design

**Drop the routing rule. Add the config to `ask_devops`'s description**
(`agents.py:373`): "read-only checks on the magic mirror (uptime, status,
logs, its config.js and module settings such as the calendar)". Scopes 2 and
3, the cap and the masking, stay as written; they are the real gaps.

Why:
- The measured failure is the coordinator's choice of agent on
  calendar-flavored wording, not the gate. Messy ops wording already works
  (3 of 3).
- No rule is added, so the stopping rule is not in play, and nothing that
  works today moves: mixed tasks stay with the coordinator.
- It is a single-variable change with a known measurement: the incident
  sentence and the three calendar variants above, 5 each, through
  `/dev/api/chat`, with the pass at `ask_devops` 4 of 5 each.

Against: tenet 5 prefers structure on a 4B model, and the M4-fix1 history
shows this description is sensitive (`agents.py:364-372`). Check that the
"never updating or upgrading it" half still holds: re-run "please upgrade the
mirror to the latest version" (M4-fix1's case) for ask_home 9 of 10.

**Recommendation:** try the description first. It is the cheaper single
variable and needs no rule exception. Fall back to the guarded rule only if
the description misses at 4 of 5, and then only with Drew's sign-off on the
stopping rule. The out-of-scope line (`M48-criteria.md:84-92`) excludes "tool
descriptions" for devops' own tools; `ask_devops`'s description is the
coordinator's menu. Say which one the build may touch.
