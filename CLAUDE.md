# CLAUDE.md

Guidance for Claude Code in this repo.

## Project

A Groq-backed LLM fallback agent plus a web search tool for Home Assistant voice.
`PLAN.md` has the design, phases and open questions. Keep its checkboxes current.
`README.md` has the deploy and test commands.

**What goes where:**
- **This repo:** the search backend (`docker-compose.yml`, `searxng/`,
  `search-service/`), its scripts, and later the agent's prompt and function specs
  (`ha/`).
- **`~/HAProjects/HAConfigs`:** system-wide voice commands (conversation-trigger
  automations, custom sentences) and general HA config changes. That repo is
  public, and its own CLAUDE.md describes how it deploys.

## Hosts

Addresses, ssh targets and paths are local settings in `.env` (gitignored; fields
documented in `.env.example`), read by `scripts/localenv.sh` / `localenv.py`.
Never write an IP address or username into a tracked file: the pre-commit hook
(`scripts/check-secrets.sh`, enabled with `git config core.hooksPath .githooks`)
refuses private IPs and secrets. In `ha/`, use a `__PLACEHOLDER__` that
`apply-agent.py` fills in (`__SEARCH_URL__`, `__SEARCH_TOKEN__`).

- **Search backend ("voice server"):** `VOICE_SSH_HOST` (user in the docker
  group, no passwordless sudo). Arch Linux, RTX 3050. Deploy dir
  `VOICE_REMOTE_DIR`. faster-whisper (HA's speech-to-text) runs there
  too, from `/opt/faster-whisper`: don't disturb it. No `rsync` or `git` on the
  server, so `deploy.sh` uses tar over ssh.
- **Home Assistant:** HA OS 2026.12, `HA_URL`, ssh `HA_SSH_HOST`. HACS no longer
  exists (replaced in 2026.11 by the built-in Marketplace, websocket
  `marketplace/*`). `scripts/ha_ws.py` sends websocket commands with the token in
  `HA_TOKEN_FILE`.

## Rules

- The agent's settings (`ha/`) are canonical in git: change them there and run
  `scripts/apply-agent.py`, never in the HA UI only. Check with `--diff`.
- Follow-ups: when the agent's reply ends in "?" or contains an offer such as "would
  you like", Extended OpenAI Conversation sets `continue_conversation`, and HA sends
  the next turn only to the agent, skipping local commands. Clarifying questions
  are wanted (the mic stays open for the answer), but the reply to a command that
  reached the agent must be the fixed statement, never a question, or a misheard
  "play X" loops (PLAN.md, Phase 5). Test with `CONVERSE=1 scripts/test-pipeline.py`.
- Never print or display the Groq key or `SEARCH_TOKEN`. Pipe them from the voice
  server's `.env` straight into their destination, as `apply-agent.py` does.
- Groq free tier (gpt-oss-20b): 8,000 tokens/minute. Pace tests about 20 s apart;
  bursts cause silent 429 retries and misleadingly slow replies.
- Never commit `.env` or API keys. The Groq key lives only in the voice
  server's `.env` (template `server.env.example`) and, later, in the HA integration.
- `POST /search` requires the `SEARCH_TOKEN` bearer token (port 8765 is open to the
  LAN, and every search spends Groq quota). Keep the request-size and socket-timeout
  checks in `do_POST`.
- `search-service` uses only the Python standard library. Keep it that way
  unless there's a real need.
- `message` in every `/search` response must be speakable text (HA reads it
  straight to Piper), including errors.
- `/health` must not run a real search: Docker polls it, and frequent searches
  get SearXNG rate-limited by the upstream engines.
- Test against the live service with `scripts/test-search.sh`. To test locally,
  run `SEARXNG_SECRET=x docker compose -p vallm-localtest up -d --build` and
  `SEARCH_URL=http://127.0.0.1:8765 scripts/test-search.sh`, then `down` it.
