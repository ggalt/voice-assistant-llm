# voice-assistant-llm

A cloud-LLM fallback agent and a web search tool for the Home Assistant voice
satellites, based on <https://www.adamwolff.net/blog/voice-assistant>.
See [PLAN.md](PLAN.md) for the design and the remaining phases.

## Setup

There are two settings files, both gitignored and never committed:

| File | Where | What | Template |
|---|---|---|---|
| `.env` | this repo, on your computer | where things are: Home Assistant's URL and ssh target, the voice server's ssh target and folder, the search service URL | `.env.example` |
| `.env` | the voice server, in `VOICE_REMOTE_DIR` | secrets: Groq key, `SEARCH_TOKEN`, SearXNG secret, model | `server.env.example` |

1. **ssh access.** You need key-based ssh to Home Assistant (the Terminal & SSH
   add-on, user `root`) and to the voice server (a user in its `docker` group).
   Host aliases in `~/.ssh/config` keep `.env` short:
   ```
   Host ha
       HostName <home-assistant-ip>
       User root
   Host voice
       HostName <voice-server-ip>
       User <your-user>
   ```
2. **A Home Assistant token.** Profile → Security → Long-lived access tokens.
   Save it to a file, e.g. `~/.config/ha-voice-sync/token`, and `chmod 600` it.
3. **The local `.env`.**
   ```bash
   cp .env.example .env && chmod 600 .env
   $EDITOR .env    # replace every <placeholder>
   ```
   Scripts stop with a message naming any setting that is missing or still a
   `<placeholder>`. A variable set in the environment overrides `.env`.
4. **The pre-commit check** (once per clone), which refuses commits containing
   API keys, tokens or private IP addresses:
   ```bash
   git config core.hooksPath .githooks
   scripts/check-secrets.sh --all     # check the whole tree
   ```
5. **The server's `.env`** is created by the first `scripts/deploy.sh` (below);
   you only add the Groq key to it.

## Search backend

Runs on the voice server (`VOICE_SSH_HOST`) in `VOICE_REMOTE_DIR`, with Docker
Compose. Mine also runs faster-whisper (`/opt/faster-whisper`) for HA's speech-to-text.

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
# once: create the folder on the server (asks for your sudo password there)
ssh -t voice 'sudo install -d -o $(whoami) -g docker -m 775 /opt/voice-assistant-llm'

scripts/deploy.sh          # copy, build, start, wait for /health
scripts/deploy.sh --pull   # also update the SearXNG image
scripts/deploy.sh status   # containers + /health
scripts/deploy.sh logs     # search-service log (query, timings, errors)
```

The first deploy creates the server's `.env` from `server.env.example` and fills in
random `SEARXNG_SECRET` and `SEARCH_TOKEN` values. Secrets live only there.
Home Assistant needs `SEARCH_TOKEN` for its search function's `Authorization`
header; `apply-agent.py` and `test-search.sh` read it from there over ssh, so it
never has to be copied by hand. To add the Groq key:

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
                                # extended_openai_functions.yaml (filling in
                                # __SEARCH_URL__ and __SEARCH_TOKEN__)
```

Never edit the agent's settings in the UI without copying the change back here.

```bash
scripts/test-conversation.sh "who won the world series"      # ask the Groq agent
AGENT=conversation.home_assistant scripts/test-conversation.sh "..."
scripts/ha_ws.py '{"type": "assist_pipeline/pipeline/list"}'  # any websocket command

# Through the "Local + LLM" pipeline as the Kitchen Echo (commands run for real!)
scripts/test-pipeline.py "what's on my shopping list" "who won the world series"
CONVERSE=1 scripts/test-pipeline.py "what time does it close" "the library"   # one conversation
```

`test-pipeline.py` shows who answered (local or the agent) and marks a reply that
keeps the microphone open for a follow-up. The agent may ask a clarifying question,
which keeps the mic open; HA then sends the answer to the agent only, skipping local
commands. So the agent answers a command that reaches it with a statement, never a
question: otherwise a misheard command would loop (see PLAN.md, Phase 5).

Groq's free tier allows 8,000 tokens/minute for gpt-oss-20b. A search question
uses about three calls, so leave ~20 s between test questions. Over the limit,
replies get slow (silent retries) rather than failing.

## License

MIT; see [LICENSE](LICENSE).
