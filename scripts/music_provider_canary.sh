#!/usr/bin/env bash
# Music provider canary — fired daily by kronk-music-canary.timer (one-shot).
#
# MA checks the YouTube Music cookie only when the provider loads (the
# Premium/format-141 probe in providers/ytmusic handle_async_init), and a dead
# cookie still streams signed-out — so a cookie can be dead for days with
# nothing noticing until a restart (INVESTIGATION_2026-10-06_youtube_cookie.md).
# This reloads the YouTube Music provider once a day — which re-runs MA's own
# check — and reports whether ytmusic / pandora / filesystem_local are
# available. Skipped (logged) if any speaker is playing YouTube at the time.
# One HA mobile-app push per failure, 24 h cooldown; state, including the
# first day a provider was seen dead, in data/music_canary.json.
#
# The failure message carries MA's own reason for each unavailable provider:
# its last_error from config/providers/get, and for ytmusic the reload's
# error too, each cut to ERR_MAX (160) characters so a phone notification
# shows it; the full text goes to the log. "MA gave no reason" when MA has
# none. The "paste a fresh cookie" hint is added only when the ytmusic error
# is MA's LoginFailed (error_code 6) or cookie text (M39; the 2026-11-27
# yt-dlp challenge-solver outage was pushed as a cookie problem).
#
# Test hooks (unset in production): MUSIC_CANARY_PLAYING_CMD prints the
# count of speakers playing YouTube Music, MUSIC_CANARY_PROBE_CMD prints the
# probe's JSON line, MUSIC_CANARY_NOTIFY_CMD is called as `CMD TAG TITLE MSG`
# in place of ha_notify (tests/test_music_provider_canary.py).
#
# Operations:
#   run now:  scripts/music_provider_canary.sh      (exit 0 pass, 1 fail, 3 skipped)
#   timer:    systemctl --user list-timers kronk-music-canary.timer
#   log:      journalctl --user -u kronk-music-canary.service -n 50
set -uo pipefail
REPO_DIR="${KRONK_REPO_DIR:-/home/drew/git-repos/drawsmcgraw/kronk}"
STATE_FILE="${STATE_FILE:-$REPO_DIR/data/music_canary.json}"
COOLDOWN_SEC="${COOLDOWN_SEC:-86400}"
YT_INSTANCE="${YT_INSTANCE:-ytmusic--kGmHoQDn}"
NOTIFY_LOG_PREFIX="music-canary"
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') music-canary: $*"; }
source "$REPO_DIR/scripts/lib/notify.sh"
load_ha_token || exit 2

ERR_MAX="${ERR_MAX:-160}"

if [ -n "${MUSIC_CANARY_PLAYING_CMD:-}" ]; then
  playing_yt=$(bash -c "$MUSIC_CANARY_PLAYING_CMD")
else
  playing_yt=$(curl -s -H "Authorization: Bearer $HA_TOKEN" "$HA_URL/api/states" \
    | jq -r '[.[] | select(.entity_id|startswith("media_player.")) | select(.state=="playing") | select((.attributes.media_content_id // "")|startswith("ytmusic"))] | length')
fi
if [ "${playing_yt:-0}" != "0" ]; then log "a speaker is playing YouTube Music — reload skipped"; exit 3; fi

# Probe: reload ytmusic, wait, then print one JSON line:
#   {"available": {domain: bool}, "errors": {domain: [{"code": int|null, "message": str}]},
#    "reload_error": str|null}
# "errors" holds MA's last_error (config/providers/get) for each unavailable
# domain's configured instances; an empty list means MA recorded none.
probe() {
  docker exec -i kronk-tool_service-1 python - "$YT_INSTANCE" <<'PY'
import asyncio, json, sys, main
inst = sys.argv[1]
DOMAINS = ("ytmusic", "pandora", "filesystem_local")
def norm(err):
    # last_error is MA's ProviderError dict; older configs may hold a plain string
    if not err:
        return None
    if isinstance(err, dict):
        return {"code": err.get("error_code"), "message": str(err.get("message") or "")}
    return {"code": None, "message": str(err)}
async def go():
    reload_error = None
    try:
        await main.ma_command("config/providers/reload", instance_id=inst)
    except main.MAError as e:
        reload_error = str(e)
    await asyncio.sleep(20)
    r = await main.ma_command("providers")
    avail = {p["domain"]: bool(p.get("available")) for p in r if p.get("domain") in DOMAINS}
    errors = {}
    down = [d for d in DOMAINS if not avail.get(d)]
    if down:
        try:
            confs = await main.ma_command("config/providers")
        except main.MAError as e:
            print(f"config/providers failed: {e}", file=sys.stderr)
            confs = []
        for d in down:
            errors[d] = []
            for c in confs:
                if c.get("domain") != d:
                    continue
                try:
                    full = await main.ma_command("config/providers/get", instance_id=c["instance_id"])
                except main.MAError as e:
                    print(f"config/providers/get {c['instance_id']} failed: {e}", file=sys.stderr)
                    full = c
                if (le := norm(full.get("last_error"))) is not None:
                    errors[d].append(le)
    print(json.dumps({"available": avail, "errors": errors, "reload_error": reload_error}))
asyncio.run(go())
PY
}
if [ -n "${MUSIC_CANARY_PROBE_CMD:-}" ]; then
  out=$(bash -c "$MUSIC_CANARY_PROBE_CMD" 2>&1)
else
  out=$(probe 2>&1)
fi
probe_json=$(echo "$out" | grep -E '^\{' | tail -1)
[ -z "$probe_json" ] && { log "probe failed: ${out:0:200}"; probe_json='{}'; }
avail=$(jq -c '.available // {}' <<<"$probe_json" 2>/dev/null || echo '{}')
log "available: $avail"
failures=()
for d in ytmusic pandora filesystem_local; do
  [ "$(jq -r --arg d "$d" '.[$d] // false' <<<"$avail")" = "true" ] || failures+=("$d")
done
mkdir -p "$(dirname "$STATE_FILE")"; now=$(date +%s); today=$(date +%F)
prev=$(cat "$STATE_FILE" 2>/dev/null || echo '{}')
if [ "${#failures[@]}" -eq 0 ]; then
  log PASS; jq --arg t "$(date -Iseconds)" '{last_run:$t, result:"pass", last_alert:(.last_alert // 0)}' <<<"$prev" > "$STATE_FILE"; exit 0
fi
first_dead=$(jq -r '.first_dead // empty' <<<"$prev"); [ -z "$first_dead" ] && first_dead=$today

# MA's reason per failing provider: its last_error messages, plus the reload
# error for ytmusic (the instance this script reloads), deduplicated.
reason_of() {
  jq -r --arg d "$1" '
    [ (.errors[$d] // [])[] | .message | select(. != null and . != "") ]
    + (if $d == "ytmusic" and ((.reload_error // "") != "") then ["reload: " + .reload_error] else [] end)
    | unique | join("; ")' <<<"$probe_json" 2>/dev/null
}
# Cookie hint only for MA's LoginFailed (error_code 6) or its cookie wording
# (cookies_expired, "Invalid Cookie detected", "fresh cookie"); yt-dlp's
# generic "--cookies" advice does not count.
cookie_error() {
  jq -e '
    ([ (.errors.ytmusic // [])[] | select(.code == 6) ] | length > 0)
    or ([ ((.errors.ytmusic // [])[] | .message), (.reload_error // "") ]
        | map(test("cookies? (have )?expired|invalid cookie|fresh cookie|login ?failed"; "i")) | any)
  ' <<<"$probe_json" >/dev/null 2>&1
}
cut() { local t="$1"; if (( ${#t} > ERR_MAX )); then echo "${t:0:$((ERR_MAX-1))}…"; else echo "$t"; fi; }

parts=(); reasons_full=()
for d in "${failures[@]}"; do
  r=$(reason_of "$d")
  if [ -z "$r" ]; then parts+=("$d: MA gave no reason"); else parts+=("$d: $(cut "$r")"); reasons_full+=("$d: $r"); fi
done
joined=""; for x in "${parts[@]}"; do joined="${joined:+$joined | }$x"; done
msg="Not available (first seen $first_dead): $joined"
[[ "$msg" =~ [.…!?]$ ]] || msg="$msg."
if [[ " ${failures[*]} " == *" ytmusic "* ]] && cookie_error; then
  msg="$msg YouTube: paste a fresh cookie (docs/features/voice-music-control.md)."
fi
for r in "${reasons_full[@]}"; do log "MA error ${r:0:2000}"; done
log "FAIL: $msg"
last_alert=$(jq -r '.last_alert // 0' <<<"$prev")
notify() {
  if [ -n "${MUSIC_CANARY_NOTIFY_CMD:-}" ]; then "$MUSIC_CANARY_NOTIFY_CMD" "$@"; else ha_notify "$@"; fi
}
if (( now - last_alert >= COOLDOWN_SEC )) && notify music-canary "Kronk music provider down" "$msg"; then last_alert=$now; fi
jq -n --arg t "$(date -Iseconds)" --arg f "${failures[*]}" --arg fd "$first_dead" --argjson la "$last_alert" --arg m "$msg" '{last_run:$t, result:"fail", failing:$f, first_dead:$fd, last_alert:$la, message:$m}' > "$STATE_FILE"
exit 1
