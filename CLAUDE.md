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

- **Search backend:** 192.168.1.11, `ssh voice` (user `alarm`, in the docker
  group, no passwordless sudo). Arch Linux, RTX 3050. Deploy dir
  `/opt/voice-assistant-llm`. faster-whisper (HA's speech-to-text) runs there
  too, from `/opt/faster-whisper`: don't disturb it. No `rsync` or `git` on the
  server, so `deploy.sh` uses tar over ssh.
- **Home Assistant:** HA OS at 192.168.1.189, `ssh ha`.

## Rules

- Never commit `.env` or API keys. The Groq key lives only in the server's
  `/opt/voice-assistant-llm/.env` and, later, in the HA integration.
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
