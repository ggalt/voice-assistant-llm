#!/usr/bin/env bash
# Ask a Home Assistant conversation agent something, as a voice satellite would.
#
#   scripts/test-conversation.sh "who won the world series"          the Groq agent
#   AGENT=conversation.home_assistant scripts/test-conversation.sh "..."   another agent
#   AGENT=pipeline scripts/test-conversation.sh "..."                 no agent_id: the default
#
# Prints the spoken reply, the response type and the round-trip time. Only use
# read-only questions: commands run for real.
set -euo pipefail
HA_URL="${HA_URL:-http://homeassistant.local:8123}"
TOKEN="$(<"${HA_TOKEN_FILE:-$HOME/.config/ha-voice-sync/token}")"
AGENT="${AGENT:-conversation.extended_openai_conversation}"
[[ $# -gt 0 ]] || { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

body="$(python3 -c 'import json,sys
d={"text": sys.argv[1], "language": "en"}
if sys.argv[2] != "pipeline": d["agent_id"] = sys.argv[2]
print(json.dumps(d))' "$*" "$AGENT")"
out="$(curl -sS -m 60 -w '\n%{time_total}' -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d "$body" "$HA_URL/api/conversation/process")"
python3 -c '
import json, sys
q, raw = sys.argv[1], sys.argv[2]
body, secs = raw.rsplit("\n", 1)
d = json.loads(body)
r = d.get("response", {})
speech = r.get("speech", {}).get("plain", {}).get("speech")
rtype = r.get("response_type")
print(f"Q: {q}\n   [{float(secs):.2f}s {rtype}] {speech}")
' "$*" "$out"
