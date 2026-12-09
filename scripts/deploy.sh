#!/usr/bin/env bash
# Deploy the search backend (SearXNG + search-service) to the voice server.
#
#   scripts/deploy.sh            copy files, (re)build and start the containers
#   scripts/deploy.sh --pull     also pull a newer SearXNG image first
#   scripts/deploy.sh status     container state and /health
#   scripts/deploy.sh logs       last 50 lines of search-service's log
#
# Settings come from .env (VOICE_SSH_HOST, VOICE_REMOTE_DIR; see .env.example).
# The server may have no rsync, so files are copied with tar over ssh. Only the files
# listed in FILES are copied; the server's .env (secrets) is never overwritten.
# On first deploy the server's .env is created from server.env.example; empty
# SEARXNG_SECRET and SEARCH_TOKEN get random values (HA needs SEARCH_TOKEN: see README).
set -euo pipefail

. "$(dirname "$0")/localenv.sh"
require_env VOICE_SSH_HOST VOICE_REMOTE_DIR
SSH_HOST="$VOICE_SSH_HOST"
REMOTE_DIR="$VOICE_REMOTE_DIR"
FILES=(docker-compose.yml server.env.example searxng search-service)

REPO="$(cd "$(dirname "$0")/.." && pwd)"
die()  { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }

ssh -o BatchMode=yes -o ConnectTimeout=8 "$SSH_HOST" true 2>/dev/null \
  || die "cannot SSH to '$SSH_HOST'. Is your key loaded (ssh-add)?"

remote() { ssh "$SSH_HOST" "cd '$REMOTE_DIR' && $*"; }

wait_healthy() {
  local i out
  for i in $(seq 1 20); do
    out="$(ssh "$SSH_HOST" "curl -fsS -m 5 http://127.0.0.1:8765/health" 2>/dev/null)" && {
      info "Healthy: $out"; return 0; }
    sleep 2
  done
  echo "search-service did not become healthy. Recent logs:" >&2
  remote "docker compose logs --tail 30" >&2 || true
  return 1
}

case "${1:-}" in
  status)
    remote "docker compose ps"
    ssh "$SSH_HOST" "curl -sS -m 5 http://127.0.0.1:8765/health"; echo
    exit 0 ;;
  logs)
    remote "docker compose logs --tail 50 search-service"; exit 0 ;;
  ""|--pull) ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac

ssh "$SSH_HOST" "test -d '$REMOTE_DIR' && test -w '$REMOTE_DIR'" || die "$REMOTE_DIR is missing or not writable on $SSH_HOST. Create it once (needs your sudo password):
  ssh -t $SSH_HOST 'sudo install -d -o \$(whoami) -g docker -m 775 $REMOTE_DIR'"

[[ -z "$(git -C "$REPO" status --porcelain -- "${FILES[@]}" 2>/dev/null)" ]] \
  || echo "NOTE: deploying uncommitted changes in: $(git -C "$REPO" status --porcelain -- "${FILES[@]}" | awk '{print $2}' | xargs)"

settings_sum() { ssh "$SSH_HOST" "md5sum '$REMOTE_DIR/searxng/settings.yml' 2>/dev/null | cut -d' ' -f1"; }
before_settings="$(settings_sum)"
info "Copying files to $SSH_HOST:$REMOTE_DIR"
# Remove the copied folders first so files deleted locally disappear on the server.
remote "rm -rf searxng search-service"
tar -C "$REPO" --exclude='__pycache__' -czf - "${FILES[@]}" | ssh "$SSH_HOST" "tar -C '$REMOTE_DIR' -xzf -"

# Create .env if missing, and fill in any secret that's empty (keeps existing values).
remote "rm -f .env.example"   # the template's old name
remote "umask 077 && { test -f .env || cp server.env.example .env; }"
for var in SEARXNG_SECRET SEARCH_TOKEN; do
  if ! remote "grep -Eq '^$var=.+' .env"; then
    info "Generating $var in the server's .env"
    val="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    remote "grep -q '^$var=' .env && sed -i 's/^$var=.*/$var=$val/' .env || echo '$var=$val' >> .env"
  fi
done
remote "chmod 600 .env"

[[ "${1:-}" == "--pull" ]] && { info "Pulling images"; remote "docker compose pull searxng"; }
info "Building and starting containers"
remote "docker compose up -d --build --remove-orphans"
# settings.yml is a bind mount: compose doesn't recreate searxng when it changes.
if [[ -n "$before_settings" && "$before_settings" != "$(settings_sum)" ]]; then
  info "searxng/settings.yml changed: restarting searxng"
  remote "docker compose restart searxng"
fi
wait_healthy
