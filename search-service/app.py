"""Web search for the Home Assistant voice assistant.

POST /search {"query": "..."} -> {"status": "ok"|"error", "message": "<speakable answer>",
                                  "sources": [...], "summarized": true|false}
GET  /health                  -> {"status": "ok", "searxng": bool, "groq": bool}

POST /search needs "Authorization: Bearer $SEARCH_TOKEN" when SEARCH_TOKEN is set.

Searches SearXNG (JSON API), then asks Groq (OpenAI-compatible chat API) to answer the
question in one or two spoken sentences from the top results. Without a Groq key, or
when Groq fails, it falls back to the best result's snippet. `message` is always text
that can be spoken as-is, also on errors, because HA reads it straight to Piper.

Standard library only: low traffic (a few requests a day) needs no framework.
"""

import concurrent.futures
import datetime
import hmac
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080").rstrip("/")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
TOP_RESULTS = int(os.environ.get("TOP_RESULTS", "5"))
RECENT_RESULTS = int(os.environ.get("RECENT_RESULTS", "3"))   # from a past-month search
GROQ_REASONING_EFFORT = os.environ.get("GROQ_REASONING_EFFORT", "low")
SEARCH_TIMEOUT = float(os.environ.get("SEARCH_TIMEOUT", "8"))
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "10"))
PORT = int(os.environ.get("PORT", "8765"))
# Shared secret HA sends as "Authorization: Bearer <token>". Port 8765 is on the
# LAN, and every search spends Groq quota. Empty = no auth (local testing only).
SEARCH_TOKEN = os.environ.get("SEARCH_TOKEN", "").strip()
MAX_BODY = 10_000
TZ_NAME = os.environ.get("TZ", "UTC")

log = logging.getLogger("search-service")

SYSTEM_PROMPT = """You answer questions for a voice assistant. Your answer is read aloud.
Today is {today}.
Rules:
- Answer in one or two short, complete sentences, using only the search results below.
- Start with exactly what was asked (a date or time for "when", a place for "where",
  a number for "how much" or "how many", a name for "who"), inside a complete sentence:
  "The library opens at nine tomorrow morning." rather than just "9 a.m."
- Results can be out of date. Prefer the most recent information, judging by today's
  date; results marked "published in the past month" are the most current. For "next", "upcoming" or "reopen" questions, ignore dates that have already
  passed. For "most recent" or "latest", pick the newest event in the results.
- Before answering, compare any date in your answer with today's date. An event
  dated before today has already happened: never call it next, upcoming or
  scheduled. If every event in the results is in the past, say you couldn't find
  the next one.
- If the results don't contain what was asked, say you couldn't find it, then give
  the closest useful fact in a few words.
- Plain spoken English: no URLs, markdown, lists, emoji or source citations. Write
  scores and ranges with "to" ("29 to 13", "9 to 5"), and use only plain hyphens
  and spaces.
- Don't mention "search results" or add disclaimers."""

NO_RESULTS = "Sorry, I couldn't find anything about that."
SEARCH_DOWN = "Sorry, web search isn't working right now."


class UpstreamError(Exception):
    pass


def http_json(url, *, data=None, headers=None, timeout):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    if body is not None:
        req.add_header("Content-Type", "application/json")
    # Groq sits behind Cloudflare, which rejects urllib's default User-Agent.
    req.add_header("User-Agent", "voice-assistant-search/1.0")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read(300).decode(errors="replace")
        raise UpstreamError(f"{url.split('?')[0]}: HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise UpstreamError(f"{url.split('?')[0]}: {e}") from e


def searxng_search(query, time_range=None, limit=TOP_RESULTS):
    """Return (answers, results) from SearXNG; results are trimmed dicts."""
    q = {"q": query, "format": "json", "language": "en", "safesearch": 1}
    if time_range:
        q["time_range"] = time_range
    params = urllib.parse.urlencode(q)
    data = http_json(f"{SEARXNG_URL}/search?{params}", timeout=SEARCH_TIMEOUT)
    answers = [a.get("answer", "") if isinstance(a, dict) else str(a) for a in data.get("answers", [])]
    answers = [clean(a) for a in answers if a]
    # Infoboxes (Wikipedia/Wikidata summaries) are often the best short answer.
    for box in data.get("infoboxes", [])[:1]:
        if box.get("content"):
            answers.append(clean(f"{box.get('infobox', '')}: {box['content']}")[:600])
    results = []
    for r in data.get("results", []):
        content = clean(r.get("content", ""))
        if not content:
            continue
        results.append({"title": clean(r.get("title", "")), "content": content[:500],
                        "url": r.get("url", ""), "date": r.get("publishedDate") or ""})
        if len(results) >= limit:
            break
    return answers, results


def search_with_recent(query):
    """Normal search plus a past-month search, run in parallel.

    Pages about past events often outrank current ones ("when does Sonora Pass
    reopen" in December finds April's reopening; the past month has "closed for
    the season"). Recent results come first, marked; duplicates are dropped. Only
    some engines support time_range, so the normal search stays the backbone, and
    a failed recent search is ignored.
    """
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        normal = pool.submit(searxng_search, query)
        recent = pool.submit(searxng_search, query, "month", RECENT_RESULTS)
        answers, results = normal.result()           # its errors propagate
        try:
            _, recent_results = recent.result()
        except UpstreamError as e:
            log.warning("recent search failed, using normal results only: %s", e)
            recent_results = []
    seen = set()
    merged = []
    for r in [dict(r, recent=True) for r in recent_results] + results:
        if r["url"] not in seen:
            seen.add(r["url"])
            merged.append(r)
    return answers, merged


def groq_answer(query, answers, results):
    lines = [f"Direct answer: {a}" for a in answers]
    for i, r in enumerate(results, 1):
        date = f" ({r['date'][:10]})" if r["date"] else ""
        tag = " [published in the past month]" if r.get("recent") else ""
        lines.append(f"[{i}]{tag} {r['title']}{date}: {r['content']}")
    today = datetime.datetime.now().strftime("%A, %B %-d, %Y")
    payload = {
        "model": GROQ_MODEL,
        "temperature": 0.3,
        # Room for the model's reasoning tokens too; the prompt keeps answers short.
        "max_tokens": 400,
        **reasoning_params(GROQ_MODEL),
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT.format(today=today)},
            {"role": "user", "content": f"Question: {query}\n\nSearch results:\n" + "\n".join(lines)},
        ],
    }
    data = http_json(f"{GROQ_BASE_URL}/chat/completions", data=payload,
                     headers={"Authorization": f"Bearer {GROQ_API_KEY}"}, timeout=LLM_TIMEOUT)
    text = data["choices"][0]["message"]["content"]
    return speakable(text)


def reasoning_params(model):
    """Groq's current text models all reason before answering (2026-12-09:
    llama-3.1-8b-instant is gone). Keep it brief and leave it out of the reply."""
    if "gpt-oss" in model:
        return {"reasoning_effort": GROQ_REASONING_EFFORT, "include_reasoning": False}
    if "qwen" in model:
        return {"reasoning_effort": "none"}
    return {}


def fallback_answer(answers, results):
    """Best snippet, cut to about two sentences, when there is no LLM."""
    text = answers[0] if answers else results[0]["content"]
    text = re.sub(r"\s*(\.\.\.|…)\s*$", ".", text)    # snippets are cut off with "..."
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return speakable(" ".join(sentences[:2]))[:300]


def clean(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def speakable(text):
    """Strip things TTS reads badly: markdown, URLs, citation marks."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"[\u2010\u2011\u2012\u00ad]", "-", text)   # odd hyphens TTS may misread
    text = re.sub(r"[\u00a0\u202f\u2007\u2009]", " ", text)   # no-break / narrow spaces
    # Ranges ("1990–2000", "9 am – 5 pm") read as "to"; a minus attached to a number
    # ("−65 °C", "to -153") reads as "minus"; any other spaced dash is a pause.
    text = re.sub(r"(\d|\b[ap]\.?m\.?)\s?[\u2013\u2014]\s?(?=\d)", r"\1 to ", text, flags=re.I)
    text = re.sub(r"(?<![\w.])[\u2212\u2013\u2014-](?=\d)", "minus ", text)
    text = re.sub(r"\s[\u2013\u2014]\s", ", ", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\[\d+(?:,\s*\d+)*\]", "", text)      # [1], [2, 3]
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return re.sub(r"\s+([.,!?;:])", r"\1", clean(text))


def handle_search(query):
    t0 = time.monotonic()
    try:
        answers, results = search_with_recent(query)
    except UpstreamError as e:
        log.error("searxng failed: %s", e)
        return 502, {"status": "error", "message": SEARCH_DOWN}
    t_search = time.monotonic() - t0
    if not answers and not results:
        return 200, {"status": "ok", "message": NO_RESULTS, "sources": [], "summarized": False}

    summarized = False
    message = None
    if GROQ_API_KEY:
        try:
            message = groq_answer(query, answers, results)
            summarized = bool(message)
        except (UpstreamError, KeyError, IndexError, TypeError) as e:
            log.error("groq failed, using top snippet: %s", e)
    if not message:
        message = fallback_answer(answers, results)

    log.info("query=%r search=%.2fs total=%.2fs summarized=%s results=%d",
             query, t_search, time.monotonic() - t0, summarized, len(results))
    return 200, {"status": "ok", "message": message, "summarized": summarized,
                 "sources": [{"title": r["title"], "url": r["url"]} for r in results]}


def handle_health():
    # /healthz, not a real search: Docker polls this, and real searches every
    # minute would get SearXNG rate-limited by the engines it queries.
    try:
        with urllib.request.urlopen(f"{SEARXNG_URL}/healthz", timeout=3) as resp:
            searxng_ok = resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.warning("health: searxng: %s", e)
        searxng_ok = False
    return (200 if searxng_ok else 503), {
        "status": "ok" if searxng_ok else "degraded",
        "searxng": searxng_ok, "groq": bool(GROQ_API_KEY), "model": GROQ_MODEL}


class Handler(BaseHTTPRequestHandler):
    server_version = "voice-search/1.0"
    timeout = 15          # seconds; drops clients that stall mid-request

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") == "/health":
            self._send(*handle_health())
        else:
            self._send(404, {"status": "error", "message": "not found"})

    def do_POST(self):
        if self.path.rstrip("/") != "/search":
            return self._send(404, {"status": "error", "message": "not found"})
        if SEARCH_TOKEN:
            sent = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(sent.encode(), SEARCH_TOKEN.encode()):
                log.warning("rejected /search from %s: bad or missing token", self.client_address[0])
                return self._send(401, {"status": "error", "message": "Web search isn't authorized."})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY:     # also stops read(-1), which waits for EOF
            return self._send(400, {"status": "error", "message": "I didn't catch what to search for."})
        try:
            query = str(json.loads(self.rfile.read(length)).get("query", "")).strip()
        except (ValueError, AttributeError):
            query = ""
        if not query:
            return self._send(400, {"status": "error", "message": "I didn't catch what to search for."})
        self._send(*handle_search(query[:300]))

    def log_message(self, fmt, *args):   # route access logs through logging
        log.debug("%s " + fmt, self.address_string(), *args)


def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s")
    log.info("listening on :%d, searxng=%s, groq=%s model=%s, auth=%s",
             PORT, SEARXNG_URL, "configured" if GROQ_API_KEY else "NOT configured", GROQ_MODEL,
             "token" if SEARCH_TOKEN else "NONE")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
