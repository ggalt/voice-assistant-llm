#!/usr/bin/env bash
# Query the search service the way Home Assistant will (over the LAN).
#
#   scripts/test-search.sh                       /health plus a few sample questions
#   scripts/test-search.sh "who won the game"    one question
#
# Prints the spoken answer, whether Groq summarized it, and the round-trip time.
set -euo pipefail
. "$(dirname "$0")/localenv.sh"
require_env SEARCH_URL VOICE_SSH_HOST VOICE_REMOTE_DIR
URL="$SEARCH_URL"
# Token from the env, else read from the server's .env (it never leaves the server otherwise).
TOKEN="${SEARCH_TOKEN-$(ssh -n -o BatchMode=yes "$VOICE_SSH_HOST" "sed -n 's/^SEARCH_TOKEN=//p' '$VOICE_REMOTE_DIR/.env'" 2>/dev/null || true)}"

ask() {
  local out
  out="$(python3 -c 'import json,sys; print(json.dumps({"query": sys.argv[1]}))' "$1" |
    curl -sS -m 30 -w '\n%{http_code} %{time_total}' -H 'Content-Type: application/json' \
         ${TOKEN:+-H "Authorization: Bearer $TOKEN"} \
         --data-binary @- "$URL/search")"
  python3 -c '
import json, sys
q, raw = sys.argv[1], sys.argv[2]
body, status = raw.rsplit("\n", 1)
code, secs = status.split()
try:
    d = json.loads(body)
except ValueError:
    print(f"Q: {q}\n   HTTP {code}: {body[:300]}"); sys.exit(1)
summ, msg = d.get("summarized"), d.get("message")
print(f"Q: {q}\n   [{code} {float(secs):.2f}s summarized={summ}] {msg}")
' "$1" "$out"
}

echo "health: $(curl -sS -m 10 "$URL/health")"
if [[ $# -gt 0 ]]; then
  ask "$*"
else
  for q in "what is the capital of Australia" \
           "who won the most recent world series" \
           "how tall is mount washington" \
           "what's the weather like on mars"; do
    ask "$q"
  done
fi
