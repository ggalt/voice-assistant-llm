#!/usr/bin/env bash
# Refuse a commit that would publish a secret or a private address.
#
#   scripts/check-secrets.sh            check what is staged (the pre-commit hook runs this)
#   scripts/check-secrets.sh --all      check every tracked file as it is now
#
# Blocks, on added lines only:
#   - API keys and tokens: Groq (gsk_), OpenAI-style (sk-), GitHub (ghp_, github_pat_),
#     JWTs (eyJ...), "Bearer <long value>", long hex strings (32+), and
#     password/secret/token/api_key = <long value>
#   - private IPv4 addresses (192.168.x.x, 10.x.x.x, 172.16-31.x.x): hosts go in
#     .env (scripts) or secrets.yaml (HA), with <placeholders> in examples
# and staging these files at all: .env, secrets.yaml, *.pem, *.key, id_rsa/id_ed25519.
#
# A line containing "check-secrets: allow" is skipped. To bypass the hook once,
# when you are sure: git commit --no-verify
# The same script is in HAConfigs, voice-assistant-llm and waveshare-esp32-p4-7b;
# keep them in sync.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

SECRET_RE='gsk_[A-Za-z0-9]{20,}|\bsk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|Bearer +[A-Za-z0-9._~+/-]{20,}|\b[0-9a-fA-F]{32,}\b|(password|passwd|secret|token|api[_-]?key)["'"'"']? *[:=] *["'"'"']?[A-Za-z0-9/+_.-]{16,}'
IP_RE='\b(192\.168|10)\.[0-9]{1,3}\.[0-9]{1,3}(\.[0-9]{1,3})?\b|\b172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3}\b'
BAD_FILES_RE='(^|/)(\.env|secrets\.yaml|id_rsa|id_ed25519|[^/]*\.pem|[^/]*\.key)$'

if [[ "${1:-}" == "--all" ]]; then
  files=$(git ls-files)
  lines() { git grep -nIE "$1" -- . ':!scripts/check-secrets.sh' || true; }
else
  files=$(git diff --cached --name-only --diff-filter=ACMR)
  # "file:line: text" for added lines in the staged diff
  lines() {
    # (awk numbers the lines; grep matches, since awk regexes have no \b)
    git diff --cached -U0 --diff-filter=ACMR -- . ':!scripts/check-secrets.sh' | awk '
      /^\+\+\+ b\// { file = substr($0, 7); next }
      /^@@/ { split($3, a, ","); line = substr(a[1], 2) + 0; next }
      /^\+/ { print file ":" line ": " substr($0, 2); line++ }
    ' | grep -E "$1" || true
  }
fi

fail=0
bad_files=$(grep -E "$BAD_FILES_RE" <<<"$files" | grep -v '\.example$' || true)
if [[ -n "$bad_files" ]]; then
  echo "check-secrets: these files must never be committed:" >&2
  sed 's/^/  /' <<<"$bad_files" >&2
  fail=1
fi
for kind in secret ip; do
  re=$([[ $kind == secret ]] && echo "$SECRET_RE" || echo "$IP_RE")
  hits=$(lines "$re" | grep -v 'check-secrets: allow' || true)
  if [[ -n "$hits" ]]; then
    if [[ $kind == secret ]]; then
      echo "check-secrets: possible secret (move it to .env or secrets.yaml):" >&2
    else
      echo "check-secrets: private IP address (use a setting from .env / secrets.yaml, or a <placeholder>):" >&2
    fi
    sed -E 's/^(.{0,160}).*/  \1/' <<<"$hits" >&2
    fail=1
  fi
done
if [[ $fail == 1 ]]; then
  echo "Commit refused. Fix the lines above, or if they are safe, add 'check-secrets: allow' to the line or commit with --no-verify." >&2
  exit 1
fi
