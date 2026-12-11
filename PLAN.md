# Plan: LLM-backed voice assistant with web search

Based on Adam Wolff's write-up, <https://www.adamwolff.net/blog/voice-assistant>
(example code: <https://github.com/Staceadam/voice-assistant-example>), adapted to
this Home Assistant system. Written 2026-12-09.

## 1. What the blog builds

- **Local STT/TTS:** Whisper (Wyoming, `tiny` model, port 10300) and Piper
  (Wyoming, `en_US-lessac-medium`, port 10200).
- **Cloud LLM as the conversation agent:** the *Extended OpenAI Conversation*
  custom integration (HACS, <https://github.com/jekalmin/extended_openai_conversation>)
  pointed at Groq's OpenAI-compatible API (`https://api.groq.com/openai/v1`,
  model `llama-3.1-8b-instant`, free tier). Groq is used for its speed (~500 tok/s).
- **A web search tool:** a `search_web` function (a `type: rest` function in
  Extended OpenAI) POSTs `{query}` to a small Fastify service on port 8765. That
  service queries **SearXNG** (`/search?format=json`), takes the top 5 results and
  asks Groq again (temperature 0.3, max_tokens 150) for a 1–2 sentence answer. The
  function returns `value_json.message`, which is spoken through Piper.
- Everything runs under Docker Compose next to a Docker-installed HA.

## 2. What this system already has (checked over `ssh ha`, 2026-12-09)

| Piece | State |
|---|---|
| HA | HA OS 18.4, Core 2026.12.1, VM (qemux86-64) on a Ryzen 5 5500U, 4 vCPU, 8 GB RAM (~4.6 GB free), ~31 GB disk free |
| STT | `core_whisper` add-on (model `auto`) **and** an external faster-whisper Wyoming server at **the voice server, port 10300**. The "Local" pipeline uses the external one (`stt.faster_whisper`). |
| TTS | `core_piper` add-on; the "Local" pipeline speaks `en_GB-alba-medium` |
| Wake word | `core_openwakeword` add-on, wake word `alexa` |
| Pipeline | "Local": built-in HA agent, **Prefer handling commands locally = on** |
| Satellites | Waveshare ESP32-P4 7B, Kitchen Echo (HA Voice PE): all on "Local". (officepi is retired; its device was removed from HA on 2026-12-09.) |
| Custom commands | conversation-trigger automations and custom sentences in `~/HAProjects/HAConfigs` (music, AnyList, timers, lights, weather, utilities) |
| HACS | replaced in HA 2026.11 by the built-in Marketplace, which only had `simple_timer` installed |
| LLM agent | **none** |
| Entities exposed to Assist | **0** (current commands are all automations, which don't need exposure) |

**Conclusion:** the local half of the blog (wake word, STT, TTS, satellites) is
already done and better than the blog's (faster-whisper on a separate box). This
project adds the **cloud LLM fallback agent** and the **web search tool**, and
leaves the existing commands as they are.

## 3. Target architecture

```
satellite ──wake word──> HA pipeline "Local + LLM"
   │                         │
   │                 faster-whisper (voice server) ──text──┐
   │                                                       ▼
   │                    built-in agent first (prefer local intents):
   │                    HAConfigs automations / custom sentences / built-in intents
   │                         │ matched → handled locally, as today
   │                         │ not matched ↓
   │                    Extended OpenAI Conversation ──> Groq LLM
   │                         │ tool call: search_web(query)
   │                         ▼
   │                    search-service :8765 ──> SearXNG :8080 (JSON)
   │                         │            └──> Groq (summarise top 5 → 1–2 sentences)
   ▼                         ▼
 speaker <──── Piper TTS <── reply text
```

Key design choices:

1. **A new pipeline, not a changed one.** Clone "Local" into "Local + LLM" with
   the LLM as its agent and *Prefer handling commands locally* on. Everything
   that works today keeps going to the built-in agent; only sentences nothing
   matches reach the LLM. To roll back a satellite, set its *Assistant* select
   back to "Local".
2. **No device control by the LLM at first.** With 0 entities exposed, the LLM can
   chat and search but can't touch devices. Exposing entities (which sends their
   names and states to Groq) is a later, separate decision (Phase 8).
3. **Function definitions and prompt are kept in git.** Extended OpenAI keeps
   them in HA's `.storage` (UI options). The repo copy is the source of truth and
   gets pasted into the options dialog, like `voice_commands/` is canonical for
   automations.

## 4. Where files go

**New project: `~/HAProjects/voice-assistant-llm/`** (its own git repo, like the
other two). Everything specific to the LLM agent and the search backend goes here:

```
voice-assistant-llm/
  PLAN.md                     this file
  README.md, CLAUDE.md        setup, deploy and test notes
  docker-compose.yml          searxng + search-service
  .env.example                GROQ_API_KEY=..., SEARXNG_URL=...  (.env is gitignored)
  searxng/settings.yml        must enable `search.formats: [html, json]` (JSON is off by default)
  search-service/             small HTTP service: GET /health, POST /search
    Dockerfile, package.json, src/   (start from Staceadam/voice-assistant-example)
  ha/
    extended_openai_functions.yaml   the `search_web` function spec (and later tools)
    system_prompt.jinja              the agent's prompt template
    pipeline.md                      settings of the "Local + LLM" pipeline
  scripts/
    deploy.sh                 rsync to the Docker host + `docker compose up -d --build`
    test-search.sh            curl /health and /search
    test-conversation.sh      POST /api/conversation/process with agent_id, prints reply + timing
```

**`~/HAProjects/HAConfigs/`**: whole-system voice and config changes:

- `voice_commands/web_search.yaml` (optional, Phase 6): an explicit
  "search the web for {query}" / "look up {query}" automation that calls the
  search service directly. It works even when the LLM would have answered from
  memory, and if Groq is down.
- The `rest_command:` it needs is a `configuration.yaml` change. `ha-voice-sync.sh`
  doesn't sync `configuration.yaml` today, so either add a `packages/` folder
  (`homeassistant: packages: !include_dir_named packages`, plus a fourth set in
  the sync script) or make that one-line edit by hand and record it in the docs.
  **Recommended: `packages/`.** It keeps the config in git and deploys it the same way.
- `CLAUDE.md` / `README.md`: document the "Local + LLM" pipeline and how it
  interacts with automations (see Phase 5 checks).

**Never committed:** the Groq API key (lives in the HA integration and in `.env`
on the Docker host). HAConfigs is public.

## 5. Phases

**Where things stand (end of 2026-12-09):** Phases 0–4 and 6 are done, and both
satellites use "Local + LLM". Still open: the voice tests in Phase 5 (regression,
new questions, latency) and the one-week check in Phase 7 (Groq usage and misroutes
in the pipeline debug logs, around 2026-12-16).

### Phase 0: Decisions and accounts
- [x] Search backend host: the voice server (`ssh voice`), SSH key set up 2026-12-09.
- [x] Groq account and key (2026-12-09). `llama-3.1-8b-instant` is retired; using
      `openai/gpt-oss-20b` (see Phase 2).
- [x] Free-tier limits for gpt-oss-20b: 8,000 tokens/min, 1,000 requests/day
      (from Groq's rate-limit headers; see Phase 3).
- [x] Check that the latest Extended OpenAI Conversation release supports HA
      2026.12 (README and open issues): 2.0.3 needs ≥ 2026.10, OK.

### Phase 1: Project scaffold
- [x] `git init`, `.gitignore`, README.md, CLAUDE.md (2026-12-09).
- [x] Public on GitHub (ggalt/voice-assistant-llm, 2026-12-09), MIT license.
      Hosts and users moved out of tracked files: scripts read a gitignored `.env`
      (fields in `.env.example`), `ha/` uses `__SEARCH_URL__`, and the pre-commit
      hook `scripts/check-secrets.sh` refuses secrets and private IPs. HAConfigs
      and waveshare-esp32-p4-7b got the same setup and license.

### Phase 2: Search backend
- [x] `searxng/settings.yml`: JSON format on, limiter off (LAN only), safe search,
      secret from `SEARXNG_SECRET` in the server's `.env`. Default engines for now.
- [x] `search-service/app.py`: written in Python with only the standard library,
      instead of porting the Fastify service. Top 5 results, plus SearXNG's direct
      answers and infobox. Groq summary (temperature 0.3, max_tokens 150, today's date
      in the prompt, speakable output). 8 s / 10 s timeouts. Every response, including
      errors, has a speakable `message`. Falls back to the best snippet without a
      Groq key.
- [x] `docker-compose.yml`: SearXNG is reachable only from the server itself
      (127.0.0.1:8080, for debugging); search-service is on the LAN at :8765.
- [x] `scripts/deploy.sh` (tar over ssh, makes `.env` on first run, waits for
      health) and `scripts/test-search.sh`. Local test 2026-12-09: searches took
      0.3–1.0 s, unsummarized.
- [x] Deployed to `/opt/voice-assistant-llm` on the voice server (2026-12-09).
      `POST /search` needs the `SEARCH_TOKEN` bearer token from the server's `.env`
      (HA's function must send it). SearXNG isn't reachable from the LAN. HA can
      reach `SEARCH_URL`. Unsummarized answers take 0.3–0.7 s.
- [x] Groq key added (2026-12-09). **`llama-3.1-8b-instant` is retired.** Groq's
      text models are now `openai/gpt-oss-20b`, `openai/gpt-oss-120b` and
      `qwen/qwen3.8-27b`, all of which reason before answering. Compared on real
      search summaries, all three were correct. Chose **`openai/gpt-oss-20b`**
      (`reasoning_effort: low`, `include_reasoning: false`, max_tokens 400): it was
      usually fastest, at ~0.3 s per summary. Search answers now take 0.5–1.6 s end
      to end. Answers that don't come from search get "I couldn't find a clear answer."

### Phase 3: HA agent (done 2026-12-09)
- [x] **HACS is gone:** HA 2026.11 replaced it with the built-in **Marketplace**
      (Settings → Marketplace), and the HACS installer refuses to run on 2026.11+.
      The Marketplace was already set up here: GitHub connected, warning accepted
      on 2026-11-23. Extended OpenAI Conversation is in its catalogue, so no custom
      repository was needed.
- [x] Installed **Extended OpenAI Conversation 2.0.3**: latest stable, needs HA
      ≥ 2026.10, no open 2026.12 issues. Installed through the Marketplace
      websocket API (`marketplace/repository/install`, repository 700780425), so
      updates show under Settings → Updates. `ha core check`, then one HA restart.
      (3.0.0 is still in beta. It adds `extra_body` passthrough, which would let us
      send `reasoning_effort`.)
- [x] Config entry **"Groq"**: base URL `https://api.groq.com/openai/v1`. The key
      was piped from the voice server's `.env`, never displayed. In 2.0.x the
      agent is a **conversation subentry** (entity
      `conversation.extended_openai_conversation`); its settings live in
      `core.config_entries`.
- [x] Agent settings kept in git (`ha/agent_options.json`, `ha/system_prompt.jinja`,
      `ha/extended_openai_functions.yaml`) and applied with
      `scripts/apply-agent.py` (subentry reconfigure flow). `--diff` shows drift.
      The search token is filled in at apply time from the voice server.
      - Model `openai/gpt-oss-20b`, max_tokens **400**, temperature 0.5,
        **2** function calls per question.
      - Prompt: one or two spoken sentences. Search for anything current, at most
        once. No devices. Treat a command that reaches it as misheard ("Sorry, I
        didn't catch that. Please try again.") and never claim to have done
        something. Clarifying questions are allowed; a reply to a command never
        asks one (see the follow-up trap in Phase 5).
      - The default `execute_services` tool is removed; `search_web` is the only tool.
- [x] Checked before install, directly against Groq with the integration's
      request shape:
      - gpt-oss-20b tool calls work, and it accepts its own `reasoning` echoed back.
      - Default reasoning effort is fast enough (0.2–0.4 s), so not being able to
        send `reasoning_effort` doesn't matter.
      - With 1 function call allowed, the follow-up request is sent with
        `tool_choice: none`. If the model tries to search again, Groq returns an
        error instead of a reply. Fixed with 2 calls plus the "at most once" prompt
        rule: no retries in 16 tests.
- [x] `scripts/test-conversation.sh` through HA's conversation API: searches,
      direct answers, a joke, "misheard" commands and a fragment all answered
      correctly.
- **Groq free-tier limits for gpt-oss-20b:** **8,000 tokens/minute**, 1,000
  requests/day.
  - The token limit is the one that bites. A search question uses three calls:
    agent, summary, agent.
  - Over the limit, the OpenAI client quietly retries after HTTP 429, so replies
    take 3–7 s instead of failing.
  - Testing must be paced: about 20 s between questions.
  - If everyday use hits it, Groq's paid Developer tier raises the limits.
    Per-token prices for this model are very low; check console.groq.com.

### Phase 4: Pipeline (done 2026-12-09)
- [x] Created **"Local + LLM"** over the websocket API: a copy of "Local" (faster-whisper,
      Piper alba, `alexa`) with the agent `conversation.extended_openai_conversation`
      and *prefer handling commands locally* on. Settings and precedence are in
      `ha/pipeline.md`.
- [x] Confirmed in HA 2026.12.1's code (`assist_pipeline/default_pipeline.py`):
      conversation-trigger automations **always** run before an LLM agent, then
      local intents (with prefer local on), then the LLM.
- [x] **Test satellite: Kitchen Echo** (`select.home_assistant_voice_09dcab_assistant`
      = "Local + LLM"). officepi is retired: the officePi device (Squeezebox player,
      11 entities, unavailable and gone from LMS) was removed from HA.
- [x] `scripts/test-pipeline.py` runs text through the pipeline as the Kitchen Echo.
      Weather, shopping list, list of lists, timer status, now playing and
      "where am I" were all handled **locally**. A World Series question and a goldfish
      name went to Groq (1.9 s and 0.5 s).

### Phase 5: Testing (on the test satellite and via the API)
- [ ] **Regression, by voice on the Kitchen Echo:** music (play, skip, volume,
      Pandora), AnyList add and check off, timers (set, status, cancel), lights.
      Text tests of the read-only ones passed (Phase 4), and the code guarantees
      that automations come first. Still to check by voice: speech-to-text
      variants that fail to match locally now reach Groq instead of getting
      "Sorry, I couldn't understand". Check the pipeline debug log
      (`assist_pipeline/pipeline_debug`) for any that do.
      - **Follow-up trap (found and fixed 2026-12-11):** "Play Steely Dan Radio
        from Pandora" on the Waveshare panel got "I didn't catch that. Could you
        repeat?" three times. The first try was heard as "I play Steely Dan from
        Pandora", which matches no trigger, so it went to Groq. Extended OpenAI
        Conversation sets `continue_conversation` when a reply ends in "?" or
        contains "would you like", "do you want", "shall I" and similar
        (`conversation.py`). HA then sends the next turn to that agent only,
        skipping sentence triggers and local intents (`_intent_agent_only` in
        `assist_pipeline`). So both correctly heard retries went to Groq too.
        Fix: the agent answers a command-like request (also when it comes as the
        answer to its own question) with the fixed statement "Sorry, I didn't
        catch that. Please try again.", so the mic closes and the retry with the
        wake word goes through local commands. Clarifying questions are kept
        ("what time does it close" → "Which place?", mic open, answer goes to
        the agent); only unprompted offers ("anything else?") are dropped.
        Checked with `CONVERSE=1 scripts/test-pipeline.py`. Any future prompt
        change must keep this.
- [ ] **New:** general questions, current events (should call `search_web`),
      follow-up questions, and a mis-heard command (should not pretend to do
      anything).
- [ ] **Latency:** time wake → reply for a local command, a plain LLM answer
      and a search answer. Aim for under 3 s for a search answer. If it's slow,
      try a smaller SearXNG engine set or a different Groq model.
- [x] **Tool-calling reliability** (2026-12-09, 20 questions through "Local + LLM"
      as the Kitchen Echo, 25 s apart): **20/20 routed correctly.** All 13 questions
      that need current or local facts searched, once each. None of the 7
      conversions, math, spelling, definitions and trivia questions searched. No
      errors and no rate limiting. Searches took 1.5–2.5 s end to end; direct
      answers 0.25–0.45 s.
      - Weak answer: "when is the next SpaceX launch" named the mission, not the
        date. **Fixed 2026-12-09** (commit d7e0021), see below.
      - "Latest Artemis news" ran to three sentences.
      - The agent's replies use non-breaking hyphens ("111‑97", "NROL‑53");
        check by ear that Piper reads them well.
      - Facts weren't independently checked.

- [x] **Answer quality** (2026-12-09, after the SpaceX finding). The root causes
      were in search, not only the prompt:
      - SearXNG's two default engines failed: duckduckgo returned CAPTCHAs and
        google cse was suspended. Added brave, bing and yahoo.
      - Stale pages outranked current ones. Added a parallel past-month search
        whose results are marked as recent.
      - The 20b model ignored dates. Summaries now use gpt-oss-120b at low effort;
        medium effort truncated replies.
      - Prompt: lead with what was asked, in a complete sentence. Say what
        couldn't be found.
      - End to end on the Kitchen Echo pipeline, 7 of 7 good in 1.7–2.6 s: Super
        Bowl (Seahawks 29–13), next Winter Olympics (2030 French Alps; the agent
        put "2030" in the query itself), next SpaceX launch (December 10,
        NROL-53), Tesla Model 3 price, Sonora Pass ("closed since November,
        usually reopens late spring") and Artemis news.
      - Known limit: a question whose answer isn't in any result can still be
        answered from a stale page. 120b usually says it couldn't find it instead.

- [x] **Voice test on the Kitchen Echo** (2026-12-09).
      - Piper read "29‑13" (U+2011 from the agent's rewording) as two separate
        numbers. Both prompts now ask for "29 to 13" and plain ASCII punctuation.
      - The agent once answered "most recent Super Bowl" from memory (Chiefs,
        wrong). Its prompt now says its knowledge is out of date and lists what
        must always be searched; temperature lowered to 0.2.
        Retest: 16 of 16 searched.
      - The agent turned the search service's honest "couldn't find the next
        Winter Olympics" into "Milan" when shortening it. It now repeats search
        answers word for word.
      - One "token length (400) exceeded" reply: agent max_tokens raised to 800.

### Phase 6: HAConfigs additions (done 2026-12-09, HAConfigs feeafa2)
- [x] HAConfigs `packages/` folder, synced by `ha-voice-sync.sh` as a fourth set
      (after `custom_templates/`, before `voice_commands/`, reloaded with
      `homeassistant.reload_all`). On the server, `configuration.yaml` got
      `homeassistant: packages: !include_dir_named packages` (backup
      `configuration.yaml.bak-20261209-134218`). No restart was needed:
      `reload_all` loaded the new package.
- [x] `packages/web_search.yaml`: `rest_command.web_search`. Its bearer token is
      `!secret search_service_auth`, added to the server's `secrets.yaml` straight
      from the voice server's `.env` (backup `secrets.yaml.bak-20261209-134218`).
- [x] `voice_commands/web_search.yaml`: "search the web / the internet / online
      for X", "check the web for X", "look up X", "google X". Handled locally (no
      LLM call), 1.2–2.3 s, and it speaks the service's `message`. With the search
      service stopped it says "Sorry, web search isn't working right now".
      Bare "search for X" isn't used: it would clash with the music filter
      "search [those] [albums] for {term}".
- [x] HAConfigs `CLAUDE.md` and `README.md`: the LLM fallback pipeline, its order,
      the web search command, and `packages/`.

### Phase 7: Rollout
- [x] Waveshare panel switched to "Local + LLM" (2026-12-09). The panel itself
      has been off the network since 11:26 that day (its address unreachable),
      so the setting applies when it reconnects. Back online later that day; text
      tests through its pipeline passed. Shopping list, lists, timer status and
      "where am I" ("the Office") were handled locally. A conversion (0.2 s) and
      the most recent Super Bowl (search, 1.8 s) went to Groq. Weather, time and
      music were skipped: they change the panel's screen.
- [ ] Keep "Local" as the rollback. After a week, check the Groq usage and the
      pipeline debug logs for misroutes.

### Phase 8: Later options (separate decisions)
- **LLM device control:** expose a curated set of entities to Assist and re-enable
      `execute_services`. Their states are then sent to Groq with each request.
- **Fully local LLM:** Ollama on a GPU box (the blog suggests an RTX 3060 12 GB
      with a Qwen 8B model; ~38 tok/s vs. ~500 on Groq). If the voice server has a GPU,
      this could live next to faster-whisper.
- More REST tools in the same service (news headlines, sports scores, etc.), the
      same way `search_web` was added.

## 6. Open questions

1. ~~Where should SearXNG + search-service run?~~ **Decided 2026-12-09: the voice server**
   (`ssh voice`, key auth). Arch Linux x86_64, 12 cores, 16 GB RAM
   (~14.7 GB free), 135 GB disk free, Docker 29.10 + Compose 5.8, the ssh user in the
   `docker` group. It already runs faster-whisper (`lscr.io/linuxserver/faster-whisper:gpu`,
   model `medium`) from `/opt/faster-whisper` on port 10300. Ports 8080 and 8765
   are free. Deploy target: `/opt/voice-assistant-llm` (to match `/opt/faster-whisper`).
   It has an **NVIDIA RTX 3050 (8 GB, ~1.9 GB used by Whisper)**, which matters
   for the fully local LLM option in Phase 8: a small model (3–4B, or 7–8B quantized)
   could fit next to Whisper.
2. **Agent integration:** the plan follows the blog (Extended OpenAI Conversation
   + Groq, now via the Marketplace). If that component doesn't work with HA 2026.12, the
   fallback is a built-in LLM integration (for example OpenRouter, OpenAI,
   Anthropic or Google), with `search_web` provided as an HA script exposed to
   Assist (a script with a description and fields becomes an LLM tool). Some of
   those also have a built-in web search option, which would remove the need
   for SearXNG.
3. **Privacy:** are you OK with any sentence that no local command matches being
   sent to Groq? This includes mis-heard commands and anything said after the
   wake word.
4. **Voice:** keep `en_GB-alba-medium` for the new pipeline (same as today)?
