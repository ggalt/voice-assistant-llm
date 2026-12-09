#!/usr/bin/env python3
"""Run sentences through an Assist pipeline's text stage, as a given satellite would.

    scripts/test-pipeline.py "what's on my shopping list" "who won the world series"
    PIPELINE="Local" DEVICE=kitchen scripts/test-pipeline.py "..."

For each sentence, prints who handled it, the reply and the time taken:
  local                       an automation (HAConfigs voice_commands/) or a local intent
                              (built-in or custom_sentences/); the event doesn't say which
  conversation.extended_...   the Groq agent (nothing local matched)

PIPELINE: pipeline name (default "Local + LLM"). DEVICE: a word in the satellite's
assist_satellite entity id (default "home_assistant_voice", the Kitchen Echo).
Commands run for real on that device: only use read-only sentences unless you mean it.
"""
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from ha_ws import HA_URL, TOKEN_FILE, WS  # noqa: E402

PIPELINE = os.environ.get("PIPELINE", "Local + LLM")
DEVICE = os.environ.get("DEVICE", "home_assistant_voice")


class Client:
    def __init__(self):
        self.ws = WS(HA_URL)
        self.ws.recv()
        self.ws.send({"type": "auth", "access_token": pathlib.Path(TOKEN_FILE).read_text().strip()})
        if self.ws.recv().get("type") != "auth_ok":
            sys.exit("authentication failed")
        self.next_id = 0

    def call(self, cmd):
        self.next_id += 1
        self.ws.send({**cmd, "id": self.next_id})
        while True:
            msg = self.ws.recv()
            if msg.get("id") == self.next_id and msg.get("type") == "result":
                if not msg.get("success"):
                    sys.exit(f"{cmd['type']}: {msg.get('error')}")
                return msg.get("result")

    def run_text(self, pipeline_id, device_id, text):
        """Run intent->intent; return (handler, reply, seconds)."""
        self.next_id += 1
        rid = self.next_id
        self.ws.send({"id": rid, "type": "assist_pipeline/run", "start_stage": "intent",
                      "end_stage": "intent", "input": {"text": text}, "pipeline": pipeline_id,
                      "device_id": device_id, "timeout": 60})
        t0, handler, reply, engine = time.monotonic(), None, None, None
        while True:
            msg = self.ws.recv()
            if msg.get("id") != rid:
                continue
            if msg.get("type") == "result" and not msg.get("success"):
                return "ERROR", msg.get("error"), 0
            ev = msg.get("event") or {}
            data = ev.get("data") or {}
            if ev.get("type") == "intent-start":
                engine = data.get("engine")
            elif ev.get("type") == "intent-end":
                out = data.get("intent_output") or {}
                resp = out.get("response") or {}
                reply = (resp.get("speech") or {}).get("plain", {}).get("speech")
                handler = "local" if data.get("processed_locally") else engine
            elif ev.get("type") == "error":
                return "ERROR", data, time.monotonic() - t0
            elif ev.get("type") == "run-end":
                return handler, reply, time.monotonic() - t0


def main():
    sentences = sys.argv[1:]
    if not sentences:
        print(__doc__.strip()); sys.exit(2)
    c = Client()
    pipes = c.call({"type": "assist_pipeline/pipeline/list"})["pipelines"]
    pipe = next((p for p in pipes if p["name"] == PIPELINE), None) or sys.exit(f"no pipeline {PIPELINE!r}")
    ents = c.call({"type": "config/entity_registry/list"})
    sat = [e for e in ents if e["entity_id"].startswith("assist_satellite.") and DEVICE in e["entity_id"]]
    if len(sat) != 1:
        sys.exit(f"DEVICE={DEVICE!r} matches {[e['entity_id'] for e in sat]}")
    print(f"pipeline {pipe['name']!r} (agent {pipe['conversation_engine']}, "
          f"prefer local {pipe['prefer_local_intents']}), device {sat[0]['entity_id']}")
    for text in sentences:
        handler, reply, secs = c.run_text(pipe["id"], sat[0]["device_id"], text)
        print(f"Q: {text}\n   [{secs:.2f}s {handler}] {reply}")


if __name__ == "__main__":
    main()
