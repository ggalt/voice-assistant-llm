# voice-assistant-llm

A cloud-LLM fallback agent and a web search tool for the Home Assistant voice
satellites, based on <https://www.adamwolff.net/blog/voice-assistant>.
See [PLAN.md](PLAN.md) for the design and the remaining phases.

## Search backend

Runs on **192.168.1.11** (`ssh voice`) in `/opt/voice-assistant-llm`, next to
faster-whisper (`/opt/faster-whisper`).

| Service | Port | What it does |
|---|---|---|
| `searxng` | 127.0.0.1:8080 (server-local only) | Metasearch engine, JSON API enabled in `searxng/settings.yml` |
| `search-service` | 8765 (LAN) | `POST /search {"query": ...}` with `Authorization: Bearer $SEARCH_TOKEN` → `{"status", "message", "summarized", "sources"}`; `GET /health` (no token) |

`search-service` (`search-service/app.py`, Python standard library only) runs two
SearXNG searches in parallel: a normal one and one limited to the past month. It
gives Groq up to 3 recent results (marked as recent) plus the normal top 5, and
asks it (`openai/gpt-oss-120b` at low reasoning effort, set by `GROQ_MODEL` /
`GROQ_REASONING_EFFORT` in `.env`) for a one- or two-sentence spoken answer that
leads with what was asked. The HA agent itself uses `gpt-oss-20b`; Groq's rate
limits are per model, so the two don't share a budget.

SearXNG's default web engines (duckduckgo, google cse) are unreliable from this
network, so `searxng/settings.yml` also enables brave, bing and yahoo. `deploy.sh`
restarts searxng when that file changes.
`message` is always speakable, including errors. Without `GROQ_API_KEY`, or if
Groq fails, it answers with the best result's snippet (`summarized: false`).

### Deploy

```bash
# once: create the folder on the server (asks for alarm's sudo password)
ssh -t voice 'sudo install -d -o alarm -g docker -m 775 /opt/voice-assistant-llm'

scripts/deploy.sh          # copy, build, start, wait for /health
scripts/deploy.sh --pull   # also update the SearXNG image
scripts/deploy.sh status   # containers + /health
scripts/deploy.sh logs     # search-service log (query, timings, errors)
```

The first deploy creates the server's `.env` from `.env.example` and fills in
random `SEARXNG_SECRET` and `SEARCH_TOKEN` values. Secrets live only there.
Home Assistant needs `SEARCH_TOKEN` for its search function's `Authorization`
header (`ssh voice "sed -n 's/^SEARCH_TOKEN=//p' /opt/voice-assistant-llm/.env"`).
`test-search.sh` reads it the same way. To add the Groq key:

```bash
ssh voice 'nano /opt/voice-assistant-llm/.env'     # set GROQ_API_KEY=...
scripts/deploy.sh                                  # recreates the container with it
```

### Test

```bash
scripts/test-search.sh                        # /health + sample questions
scripts/test-search.sh "who won last night"   # one question, with timing
```

## Home Assistant agent

The conversation agent is Extended OpenAI Conversation 2.0.3 (installed from
Settings → Marketplace). Its config entry is titled "Groq", and the agent is
`conversation.extended_openai_conversation`. Its settings live in git and are
pushed with:

```bash
scripts/apply-agent.py --diff   # how HA differs from ha/ (search token masked)
scripts/apply-agent.py          # apply ha/agent_options.json, system_prompt.jinja,
                                # extended_openai_functions.yaml
```

Never edit the agent's settings in the UI without copying the change back here.

```bash
scripts/test-conversation.sh "who won the world series"      # ask the Groq agent
AGENT=conversation.home_assistant scripts/test-conversation.sh "..."
scripts/ha_ws.py '{"type": "assist_pipeline/pipeline/list"}'  # any websocket command
```

Groq's free tier allows 8,000 tokens/minute for gpt-oss-20b. A search question
uses about three calls, so leave ~20 s between test questions. Over the limit,
replies get slow (silent retries) rather than failing.
