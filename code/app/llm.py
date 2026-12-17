"""Model calls to Groq and Gemini through their OpenAI-compatible endpoints, using only the
standard library. Every call is logged to code/logs/llm_calls.jsonl. Rate limits and server
errors are retried with backoff; if one provider keeps failing the other is tried.
"""
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from . import config

PROVIDERS = {
    "groq": ("GROQ_API_KEY", "GROQ_BASE_URL", "/openai/v1/chat/completions"),
    "gemini": ("GEMINI_API_KEY", "GEMINI_BASE_URL", "/v1beta/openai/chat/completions"),
}
FALLBACK_MODEL = {"groq": "openai/gpt-oss-20b", "gemini": "gemini-2.5-flash-lite"}


class LLMError(Exception):
    pass


def _log(entry: dict) -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.LOG_DIR / "llm_calls.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _post(provider: str, model: str, messages: list, timeout: int = 60) -> dict:
    key_var, url_var, path = PROVIDERS[provider]
    key, base = os.environ.get(key_var), os.environ.get(url_var)
    if not key or not base:
        raise LLMError(f"{key_var} or {url_var} not set")
    body = {"model": model, "messages": messages, "temperature": 0,
            "response_format": {"type": "json_object"}}
    req = urllib.request.Request(base.rstrip("/") + path, data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chat_json(messages: list, provider: str, model: str, trace_id: str, agent: str, attempts: int = 3) -> dict:
    """Call a model and return its reply parsed as JSON. Raises LLMError when it cannot."""
    order = [(provider, model), (provider, FALLBACK_MODEL[provider]),
             ("gemini" if provider == "groq" else "groq", FALLBACK_MODEL["gemini" if provider == "groq" else "groq"])]
    last = None
    for prov, mdl in order:
        for attempt in range(attempts):
            t0 = time.time()
            entry = {"time": datetime.now(timezone.utc).isoformat(), "trace_id": trace_id, "agent": agent,
                     "provider": prov, "model": mdl, "attempt": attempt + 1, "messages": messages}
            try:
                resp = _post(prov, mdl, messages)
                text = resp["choices"][0]["message"]["content"] or ""
                entry.update(response=text, usage=resp.get("usage"), latency_s=round(time.time() - t0, 2))
                _log(entry)
                start, end = text.find("{"), text.rfind("}")
                return json.loads(text[start:end + 1])
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                entry.update(error=last, latency_s=round(time.time() - t0, 2))
                _log(entry)
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(min(2 ** attempt * 2, 20))  # rate limit / server busy: back off
                    continue
                break  # 400/401/404: this model will not work, try the next one
            except LLMError as e:
                last = str(e)
                entry.update(error=last)
                _log(entry)
                break
            except (urllib.error.URLError, TimeoutError) as e:
                last = f"{type(e).__name__}: {e}"
                entry.update(error=last, latency_s=round(time.time() - t0, 2))
                _log(entry)
                break  # cannot reach this provider: move on instead of waiting
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                last = f"bad reply: {type(e).__name__}: {e}"
                entry.update(error=last, latency_s=round(time.time() - t0, 2))
                _log(entry)
    raise LLMError(f"all model attempts failed ({last})")
