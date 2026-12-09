# Assist pipeline "Local + LLM"

Created 2026-12-09 with websocket `assist_pipeline/pipeline/create` (id
`01m9dtrxah7630h2janrzcbqj9`). It's a copy of "Local" with only the agent changed.

| Setting | Value |
|---|---|
| Conversation agent | `conversation.extended_openai_conversation` (Groq, see `agent_options.json`) |
| Prefer handling commands locally | **on** |
| Speech-to-text | `stt.faster_whisper` (voice server, port 10300), `en` |
| Text-to-speech | `tts.piper`, `en_GB`, voice `en_GB-alba-medium` |
| Wake word | `wake_word.openwakeword`, `alexa` |

## Who handles a sentence

From `assist_pipeline/default_pipeline.py` (HA 2026.12.1), in order:

1. **Sentence triggers:** conversation-trigger automations (HAConfigs `voice_commands/`).
   These always run first when the agent isn't the built-in one.
2. **Local intents:** built-in intents plus HAConfigs `custom_sentences/` (timers etc.),
   because "prefer handling commands locally" is on.
3. **The Groq agent:** only when nothing local matched.

So adding an automation or custom sentence takes that phrasing away from the LLM.

## Satellites

| Satellite | Assistant select | Pipeline |
|---|---|---|
| Kitchen Echo (HA Voice PE) | `select.home_assistant_voice_09dcab_assistant` | **Local + LLM** (since 2026-12-09) |
| Waveshare ESP32-P4 panel | `select.waveshare_esp32_p4_wifi6_touch_lcd_7b_assistant` | **Local + LLM** (since 2026-12-09) |

**Rollback:** set the satellite's assistant select back to `Local`.

## Test

```bash
scripts/test-pipeline.py "what's on my shopping list" "who won the world series"
```

This runs the text stage as the Kitchen Echo and shows `local` or the agent for each
sentence. Use read-only sentences.
