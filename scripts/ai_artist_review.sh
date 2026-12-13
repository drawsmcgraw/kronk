#!/usr/bin/env bash
# ai_artist_review.sh — start the nightly AI-artist review (work item M58;
# docs/features/ai-artist-review.md).
#
# Usage:
#   scripts/ai_artist_review.sh prod            the production orchestrator (the timer's call)
#   scripts/ai_artist_review.sh dev [--cap N]   orchestrator-dev; N caps the artists this run starts
#
# POST /internal/ai_artists/run is host and compose network only: nginx
# answers 404 for /internal/ and the orchestrator refuses any request nginx
# proxied. The orchestrator publishes no host port, so the request goes
# through `docker exec` to its own localhost, as scripts/config_reload.sh
# does. The orchestrator answers 202 and runs the review as a background
# task; the page /ai-artists (or /dev/ai-artists) shows its last-run line.
# Prints "<HTTP code> <body>".
# Exit status: 0 started (202), 3 a review is already running (409), 1 otherwise.
set -uo pipefail

case "${1:-}" in
    dev)  orch=kronk-orchestrator-dev-1; port=8100 ;;
    prod) orch=kronk-orchestrator-1;     port=8000 ;;
    *)    echo "usage: $0 dev|prod [--cap N]" >&2; exit 2 ;;
esac
cap=""
if [ "${2:-}" = "--cap" ]; then
    [[ "${3:-}" =~ ^[0-9]+$ ]] || { echo "--cap takes a whole number" >&2; exit 2; }
    cap="$3"
fi

docker exec -e CAP="$cap" "$orch" python -c "
import json, os, sys, urllib.request, urllib.error
body = json.dumps({'cap': int(os.environ['CAP'])} if os.environ['CAP'] else {}).encode()
req = urllib.request.Request('http://localhost:$port/internal/ai_artists/run', data=body, method='POST',
                             headers={'Content-Type': 'application/json'})
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(resp.status, resp.read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode()); sys.exit(3 if e.code == 409 else 1)
except OSError as e:
    print('000', 'no answer:', e); sys.exit(1)
"
