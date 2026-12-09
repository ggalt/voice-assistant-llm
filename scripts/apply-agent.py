#!/usr/bin/env python3
"""Apply the repo's agent settings to the Groq conversation agent in Home Assistant.

    scripts/apply-agent.py            apply ha/ settings to the agent
    scripts/apply-agent.py --diff     show how HA's current settings differ (token masked)

Git is canonical for the agent's settings, which HA keeps in .storage:
  ha/agent_options.json              model, max_tokens, temperature, ...
  ha/system_prompt.jinja             the prompt
  ha/extended_openai_functions.yaml  tools, with placeholders filled in at apply time:
                                     __SEARCH_URL__ from SEARCH_URL in .env, and
                                     __SEARCH_TOKEN__ from the voice server's .env

The agent is the "conversation" subentry of the Extended OpenAI Conversation entry
titled ENTRY_TITLE. It is changed with the subentry "reconfigure" flow, the same
thing the UI's gear button does.
"""
import difflib
import re
import json
import os
import pathlib
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from ha_ws import HA_URL, TOKEN_FILE  # noqa: E402
from localenv import require  # noqa: E402

HA_SSH_HOST, VOICE_SSH_HOST, VOICE_REMOTE_DIR, SEARCH_URL = require(
    "HA_SSH_HOST", "VOICE_SSH_HOST", "VOICE_REMOTE_DIR", "SEARCH_URL")

DOMAIN = "extended_openai_conversation"
ENTRY_TITLE = os.environ.get("AGENT_ENTRY_TITLE", "Groq")
HA_DIR = pathlib.Path(__file__).resolve().parent.parent / "ha"
TOKEN_PLACEHOLDER = "__SEARCH_TOKEN__"
PLACEHOLDER_RE = re.compile(r"__[A-Z][A-Z0-9_]*__")
HA_TOKEN = pathlib.Path(TOKEN_FILE).read_text().strip()


def api(method, path, body=None):
    req = urllib.request.Request(f"{HA_URL}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {HA_TOKEN}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def find_agent():
    entries = [e for e in api("GET", f"/api/config/config_entries/entry?domain={DOMAIN}")
               if e["title"] == ENTRY_TITLE]
    if len(entries) != 1:
        sys.exit(f"expected one {DOMAIN} entry titled {ENTRY_TITLE!r}, found {len(entries)}")
    entry_id = entries[0]["entry_id"]
    out = subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / "ha_ws.py"),
                          json.dumps({"type": "config_entries/subentries/list", "entry_id": entry_id})],
                         capture_output=True, text=True, check=True)
    subs = [s for s in json.loads(out.stdout)[0]["result"] if s["subentry_type"] == "conversation"]
    if len(subs) != 1:
        sys.exit(f"expected one conversation subentry under {ENTRY_TITLE!r}, found {len(subs)}")
    return entry_id, subs[0]["subentry_id"], subs[0]["title"]


def search_token():
    tok = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", VOICE_SSH_HOST,
                          f"sed -n 's/^SEARCH_TOKEN=//p' '{VOICE_REMOTE_DIR}/.env'"],
                         capture_output=True, text=True, check=True).stdout.strip()
    if len(tok) < 32:
        sys.exit("could not read SEARCH_TOKEN from the voice server's .env")
    return tok


def desired(token):
    opts = json.loads((HA_DIR / "agent_options.json").read_text())
    opts["prompt"] = (HA_DIR / "system_prompt.jinja").read_text()
    funcs = (HA_DIR / "extended_openai_functions.yaml").read_text()
    if funcs.count(TOKEN_PLACEHOLDER) != 1:
        sys.exit(f"{TOKEN_PLACEHOLDER} must appear exactly once in extended_openai_functions.yaml")
    funcs = funcs.replace(TOKEN_PLACEHOLDER, token).replace("__SEARCH_URL__", SEARCH_URL.rstrip("/"))
    left = sorted(set(PLACEHOLDER_RE.findall(funcs + opts["prompt"])))
    if left:
        sys.exit(f"unfilled placeholders in ha/: {', '.join(left)}")
    opts["functions"] = funcs
    return opts


def current(entry_id, subentry_id):
    """The subentry's stored data, read over ssh (there is no read API for it)."""
    raw = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", HA_SSH_HOST,
                          "cat /root/config/.storage/core.config_entries"],
                         capture_output=True, text=True, check=True).stdout
    for e in json.loads(raw)["data"]["entries"]:
        if e["entry_id"] == entry_id:
            for s in e["subentries"]:
                if s["subentry_id"] == subentry_id:
                    return s["data"]
    sys.exit("subentry not found in core.config_entries")


def show_diff(have, want, token):
    def dump(d):   # prompt and functions are diffed line by line below
        d = {k: v for k, v in d.items() if k not in ("prompt", "functions")}
        return json.dumps(d, indent=1, sort_keys=True).splitlines()
    lines = list(difflib.unified_diff(dump(have), dump(want), "HA now", "repo", lineterm=""))
    for key in ("prompt", "functions"):
        if have.get(key) != want.get(key):
            lines += list(difflib.unified_diff(
                str(have.get(key, "")).replace(token, "<SEARCH_TOKEN>").splitlines(),
                str(want[key]).replace(token, "<SEARCH_TOKEN>").splitlines(),
                f"HA now: {key}", f"repo: {key}", lineterm=""))
    print("\n".join(lines) if lines else "HA already matches the repo.")
    return bool(lines)


def main():
    entry_id, subentry_id, title = find_agent()
    token = search_token()
    want = desired(token)
    have = current(entry_id, subentry_id)
    print(f"agent: {title!r} (entry {entry_id}, subentry {subentry_id})")
    changed = show_diff(have, want, token)
    if "--diff" in sys.argv[1:] or not changed:
        return
    flow = api("POST", "/api/config/config_entries/subentries/flow",
               {"handler": [entry_id, "conversation"], "source": "reconfigure",
                "subentry_id": subentry_id, "show_advanced_options": True})
    if flow.get("type") != "form":
        sys.exit(f"unexpected flow start: {flow}")
    res = api("POST", f"/api/config/config_entries/subentries/flow/{flow['flow_id']}", want)
    if res.get("type") == "abort" and res.get("reason") == "reconfigure_successful":
        print("Applied. The integration reloads; it answers again after a few seconds.")
    else:
        sys.exit(f"reconfigure failed: { {k: res.get(k) for k in ('type', 'reason', 'errors')} }")


if __name__ == "__main__":
    main()
