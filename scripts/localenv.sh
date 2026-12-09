# Local settings for this repo's scripts, from <repo>/.env (see .env.example).
# Source it, then name what the script needs:
#   . "$(dirname "$0")/localenv.sh"; require_env HA_URL VOICE_SSH_HOST
# Variables already set in the environment win over .env.
# The same file is in HAConfigs and voice-assistant-llm; keep them in sync.
_ENV_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.env"
if [[ -f "$_ENV_FILE" ]]; then
  while IFS='=' read -r _k _v || [[ -n "$_k" ]]; do
    [[ "$_k" =~ ^[A-Z_][A-Z0-9_]*$ ]] || continue      # skips comments and blank lines
    [[ -n "${!_k:-}" ]] && continue
    _v="${_v%\"}"; _v="${_v#\"}"; _v="${_v%\'}"; _v="${_v#\'}"; _v="${_v/#\~/$HOME}"
    export "$_k=$_v"
  done < "$_ENV_FILE"
fi
require_env() {
  local n missing=()
  for n in "$@"; do [[ -n "${!n:-}" && "${!n}" != *"<"* ]] || missing+=("$n"); done
  if (( ${#missing[@]} )); then
    echo "ERROR: set ${missing[*]} in $_ENV_FILE (copy .env.example and fill it in)" >&2
    exit 1
  fi
}
