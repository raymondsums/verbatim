"""Every model call goes through here.

Callers ask one structured question: a system prompt, a JSON schema and
the user text. They get back a dict that matches the schema, or an
LLMError with a short reason.

Which AI answers is picked on the setup page (/setup/model) and saved in
data/llm.json. Three choices:

  claude_code   (default) the Claude Code CLI on your own sign-in.
                No API key and no per-call cost beyond your plan.
  anthropic     an Anthropic API key, billed per use by Anthropic.
  openai        any server that speaks the OpenAI chat API: OpenAI,
                Google Gemini, OpenRouter, or Ollama and LM Studio on this
                computer (no key). Presets fill in the address.

With no data/llm.json, the older .env settings still work: LLM_PROVIDER
(claude-cli, anthropic or openai-compatible), ANTHROPIC_API_KEY,
LLM_BASE_URL, LLM_MODEL and LLM_API_KEY.

Rules for Claude Code:
- Only the stock `claude` binary is called, never with --bare.
- Your Claude login is never read or stored. Sign-in happens only through
  `claude` itself.
- ANTHROPIC_API_KEY is never set by Verbatim. A key pasted on the setup
  page is saved as VERBATIM_ANTHROPIC_KEY and only sent to the Anthropic
  API directly, so it can never switch Claude Code's billing.

Keys live in .env (gitignored), are never logged, and are shown masked.
Every API answer is checked against the schema, and the call is asked
again (up to RETRIES times) when the JSON is missing or wrong.

Callers pass short model names ("sonnet", "haiku"). The CLI takes those as
they are. The Anthropic API maps them to full model ids unless a model is
saved; an OpenAI-compatible server always uses the saved model.
"""

import json
import os
import re
import subprocess
import tempfile
import threading
import time

from claude_cli import find_claude

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CHOICE_PATH = os.path.join(BASE_DIR, "data", "llm.json")
ENV_PATH = os.path.join(BASE_DIR, ".env")
RETRIES = 2
DEFAULT = "claude_code"


class LLMError(Exception):
    pass


# Every default lives here, nowhere else.
PROVIDERS = {
    "claude_code": {"label": "Claude Code", "line": "Uses your Claude plan through the Claude Code app."},
    "anthropic": {"label": "Anthropic API key", "line": "A key from console.anthropic.com.",
                  "base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-5-5",
                  "key_env": "VERBATIM_ANTHROPIC_KEY"},
    "openai": {"label": "Any OpenAI-compatible model",
               "line": "OpenAI, Gemini, OpenRouter, or a model on this computer.",
               "key_env": "VERBATIM_OPENAI_KEY"},
}
PRESETS = {
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-5-mini", "key": True},
    "gemini": {"label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-2.5-flash", "key": True},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "model": "anthropic/claude-sonnet-4.5", "key": True},
    "ollama": {"label": "Ollama", "base_url": "http://localhost:11434/v1", "model": "llama3.1", "key": False},
    "lmstudio": {"label": "LM Studio", "base_url": "http://localhost:1234/v1", "model": "", "key": False},
}

# Short names used across the code, mapped to Anthropic API model ids.
_ANTHROPIC_IDS = {
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
    "opus": "claude-opus-5-5",
}

_lock = threading.Lock()


# ---------- The saved choice ----------

def _path():
    return os.environ.get("VERBATIM_LLM") or CHOICE_PATH


def _env_path():
    return os.environ.get("VERBATIM_ENV") or ENV_PATH


def _from_env():
    """The older .env settings, read when nothing was saved on the page."""
    name = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if name == "anthropic":
        return {"provider": "anthropic", "model": (os.environ.get("LLM_MODEL") or "").strip(),
                "from_env": True}
    if name == "openai-compatible":
        return {"provider": "openai", "preset": "custom", "from_env": True,
                "base_url": (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/"),
                "model": (os.environ.get("LLM_MODEL") or "").strip()}
    return {"provider": DEFAULT}


def choice():
    """{"provider", "model", "base_url", "preset"} with defaults filled in."""
    try:
        with open(_path()) as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = None
    if not isinstance(c, dict) or c.get("provider") not in PROVIDERS:
        c = _from_env()
    p = c["provider"]
    if p == "openai":
        pre = PRESETS.get(c.get("preset") or "") or {}
        c["base_url"] = (c.get("base_url") or pre.get("base_url") or "").rstrip("/")
        c["model"] = c.get("model") or pre.get("model") or ""
    return c


def provider():
    return choice()["provider"]


def is_default():
    return provider() == DEFAULT


def save_choice(provider, model="", base_url="", preset="", key=None):
    """Save the choice. key: None keeps the stored key, "" removes it."""
    if provider not in PROVIDERS:
        raise ValueError("Pick one of the three choices")
    c = {"provider": provider}
    if provider == "anthropic":
        c["model"] = (model or "").strip()
    elif provider == "openai":
        if preset and preset not in PRESETS and preset != "custom":
            raise ValueError("Unknown preset")
        c["preset"] = preset or "custom"
        c["base_url"] = (base_url or PRESETS.get(preset, {}).get("base_url") or "").strip().rstrip("/")
        c["model"] = (model or PRESETS.get(preset, {}).get("model") or "").strip()
        if not re.match(r"^https?://", c["base_url"]):
            raise ValueError("The base URL starts with http:// or https://")
        if not c["model"]:
            raise ValueError("Add a model name")
    env = PROVIDERS[provider].get("key_env")
    if env and key is not None:
        set_key(env, key.strip())
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(_path()), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, _path())
    return choice()


# ---------- Keys, in .env only ----------

def get_key(name):
    if not name:
        return ""
    try:
        with open(_env_path(), encoding="utf-8") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k.strip() == name:
                    return v.strip().strip("'\"")
    except OSError:
        pass
    return os.environ.get(name, "")


def _key_for(p):
    """The key for a provider: the one saved on the page, else the older
    .env name."""
    key = get_key(PROVIDERS[p].get("key_env"))
    if not key:
        key = os.environ.get("ANTHROPIC_API_KEY" if p == "anthropic" else "LLM_API_KEY", "")
    return key


def set_key(name, value):
    """Write NAME=value into .env, keeping every other line. "" removes it."""
    if not re.match(r"^VERBATIM_[A-Z_]+$", name):
        raise ValueError("bad key name")
    if "\n" in value or "\r" in value:
        raise ValueError("A key is one line")
    path = _env_path()
    with _lock:
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            lines = []
        lines = [l for l in lines if l.split("=", 1)[0].strip() != name]
        if value:
            lines.append("%s=%s" % (name, value))
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    os.environ.pop(name, None)


def masked(key):
    if not key:
        return ""
    return ("*" * 4) + key[-4:] if len(key) > 8 else "****"


def summary():
    """What the setup page shows. Never the key itself."""
    c = choice()
    p = c["provider"]
    model = c.get("model", "")
    if p == "anthropic" and not model:
        model = PROVIDERS["anthropic"]["model"]
    out = {"provider": p, "label": PROVIDERS[p]["label"], "model": model,
           "base_url": c.get("base_url", ""), "preset": c.get("preset", ""),
           "key": masked(_key_for(p)) if p != DEFAULT else "",
           "from_env": bool(c.get("from_env"))}
    if p == "openai" and c.get("preset") in PRESETS:
        out["label"] = PRESETS[c["preset"]]["label"]
    return out


def describe():
    """A short line for the health check: which AI and which model."""
    s = summary()
    if s["provider"] == DEFAULT:
        return {"provider": s["provider"], "label": s["label"], "binary": find_claude()}
    return {"provider": s["provider"], "label": s["label"], "model": s["model"],
            "base_url": s["base_url"], "key_set": bool(s["key"])}


# ---------- The door ----------

def run(system, schema, prompt, timeout=120, model="sonnet", claude_bin=None):
    """Ask one structured question. Returns the parsed dict."""
    c = choice()
    if c["provider"] == DEFAULT:
        return _run_claude_cli(system, schema, prompt, timeout, model, claude_bin)
    _, obj = ask(prompt, system=system, schema=schema, timeout=timeout, model=model, c=c)
    return obj


def ask(prompt, system="", schema=None, timeout=180, model="sonnet", c=None):
    """(text, parsed object or None) from the chosen API provider."""
    c = c or choice()
    p = c["provider"]
    if p == DEFAULT:
        raise LLMError("Claude Code is chosen; use the CLI path")
    last = "no answer"
    note = ""
    for attempt in range(RETRIES + 1):
        if p == "anthropic":
            text, obj = _anthropic(c, prompt + note, system, schema, timeout, model)
        else:
            text, obj = _openai(c, prompt + note, system, schema, timeout, plain=attempt > 0)
        if schema is None:
            if not text.strip():
                last = "The model sent back nothing"
                continue
            return text, None
        if obj is None:
            obj = parse_json(text)
        err = check(obj, schema)
        if not err:
            return json.dumps(obj), obj
        last = "The model's answer did not fit (%s)" % err
        note = ("\n\nYour last answer was not valid (%s). Reply with only a JSON object "
                "that matches the schema." % err)
    raise LLMError(last)


# ---------- Claude Code CLI ----------

def _run_claude_cli(system, schema, prompt, timeout, model, claude_bin):
    argv = [
        claude_bin or find_claude(), "-p",
        "--model", model or "sonnet",
        "--tools", "",
        "--no-session-persistence",
        "--output-format", "json",
        "--system-prompt", system,
        "--json-schema", json.dumps(schema),
    ]
    try:
        proc = subprocess.run(argv, input=prompt, capture_output=True,
                              text=True, timeout=timeout,
                              cwd=os.path.expanduser("~"))
    except subprocess.TimeoutExpired:
        raise LLMError(f"claude CLI timed out after {timeout}s")
    except OSError as e:
        raise LLMError(f"claude CLI could not start: {e}")
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-200:].strip()
        raise LLMError(f"claude CLI exited {proc.returncode}"
                       + (f": {tail}" if tail else ""))
    try:
        envelope = json.loads(proc.stdout)
    except ValueError:
        raise LLMError("claude CLI did not return JSON")
    if not isinstance(envelope, dict) or envelope.get("is_error"):
        raise LLMError("claude CLI reported an error")
    result = envelope.get("result")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            result = None
    if not isinstance(result, dict):
        result = envelope.get("structured_output")
    if not isinstance(result, dict):
        raise LLMError("claude CLI did not return a result")
    return result


# ---------- The APIs ----------

def _post(url, body, headers, timeout):
    import requests
    try:
        r = requests.post(url, json=body, headers=headers, timeout=timeout)
    except requests.exceptions.ConnectionError:
        raise LLMError("Nothing answered at %s. Is it running?" % url.split("/v1")[0])
    except requests.exceptions.Timeout:
        raise LLMError("The model took longer than %ss" % timeout)
    if r.status_code in (401, 403):
        raise LLMError("The key was turned down (HTTP %d). Check it and paste it again." % r.status_code)
    if r.status_code == 404:
        raise LLMError("Not found (HTTP 404). Check the model name and the base URL.")
    if r.status_code == 429:
        raise LLMError("Rate limited or out of credit (HTTP 429)")
    if r.status_code >= 400:
        # The body can name the problem ("model not found"). It never holds the key.
        msg = ""
        try:
            e = r.json().get("error")
            msg = (e.get("message") if isinstance(e, dict) else str(e or ""))[:160]
        except (ValueError, AttributeError):
            pass
        raise LLMError("HTTP %d%s" % (r.status_code, (": " + msg) if msg else ""))
    try:
        return r.json()
    except ValueError:
        raise LLMError("The answer was not JSON")


def _anthropic_model(c, model):
    if c.get("model"):
        return c["model"]
    return _ANTHROPIC_IDS.get((model or "sonnet").lower(), PROVIDERS["anthropic"]["model"])


def _anthropic(c, prompt, system, schema, timeout, model="sonnet"):
    key = _key_for("anthropic")
    if not key:
        raise LLMError("Add your Anthropic API key first")
    body = {"model": _anthropic_model(c, model), "max_tokens": 16000,
            "messages": [{"role": "user", "content": prompt}]}
    if system:
        body["system"] = system
    if schema:
        # Structured output through a forced tool call.
        body["tools"] = [{"name": "answer", "description": "Return the answer.",
                          "input_schema": schema}]
        body["tool_choice"] = {"type": "tool", "name": "answer"}
    data = _post(PROVIDERS["anthropic"]["base_url"] + "/messages", body,
                 {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
    text, obj = "", None
    for block in data.get("content") or []:
        if block.get("type") == "tool_use":
            obj = block.get("input")
        elif block.get("type") == "text":
            text += block.get("text") or ""
    if obj is not None:
        text = json.dumps(obj)
    return text, obj


def _openai(c, prompt, system, schema, timeout, plain=False):
    pre = PRESETS.get(c.get("preset") or "") or {}
    if not c.get("base_url") or not c.get("model"):
        raise LLMError("Add the model's address and name on the setup page")
    key = _key_for("openai")
    if pre.get("key") and not key:
        raise LLMError("Add your %s key first" % pre.get("label", "API"))
    if schema:
        prompt += ("\n\nReply with only a JSON object that matches this JSON Schema:\n"
                   + json.dumps(schema))
    msgs = ([{"role": "system", "content": system}] if system else []) + \
        [{"role": "user", "content": prompt}]
    body = {"model": c["model"], "messages": msgs}
    if schema and not plain:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "schema": schema}}
    headers = {"Authorization": "Bearer " + key} if key else {}
    try:
        data = _post(c["base_url"] + "/chat/completions", body, headers, timeout)
    except LLMError as e:
        # Some servers do not take response_format: ask again without it.
        if schema and not plain and str(e).startswith("HTTP 400"):
            return _openai(c, prompt, system, None, timeout, plain=True)
        raise
    try:
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
    except (AttributeError, IndexError):
        msg = {}
    return (msg.get("content") or "").strip(), None


# ---------- Checking answers ----------

def parse_json(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            try:
                return json.loads(t[a:b + 1])
            except ValueError:
                return None
    return None


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
          "integer": int, "number": (int, float), "null": type(None)}


def check(obj, schema, where="answer"):
    """'' when obj fits the schema, else what is wrong. Covers what our
    schemas use: type, properties, required, items, enum."""
    if obj is None:
        return "no JSON found"
    t = schema.get("type")
    if t:
        types = t if isinstance(t, list) else [t]
        ok = any(isinstance(obj, _TYPES.get(x, object)) and
                 not (x in ("integer", "number") and isinstance(obj, bool)) for x in types)
        if not ok:
            return "%s should be %s" % (where, "/".join(types))
    if "enum" in schema and obj not in schema["enum"]:
        return "%s is not one of %s" % (where, ", ".join(map(str, schema["enum"])))
    if isinstance(obj, dict):
        for k in schema.get("required") or []:
            if k not in obj:
                return "%s is missing %s" % (where, k)
        for k, sub in (schema.get("properties") or {}).items():
            if k in obj and isinstance(sub, dict):
                err = check(obj[k], sub, k)
                if err:
                    return err
    if isinstance(obj, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(obj):
            err = check(item, schema["items"], "%s[%d]" % (where, i))
            if err:
                return err
    return ""


# ---------- Test connection ----------

def test_connection(c=None):
    """{"ok", "says"} after one tiny real call."""
    c = c or choice()
    t0 = time.time()
    if c["provider"] == DEFAULT:
        import claude_check
        st = claude_check.status()
        if not st["ok"]:
            return {"ok": False, "says": st["fix"]}
        try:
            proc = subprocess.run([find_claude(), "-p", "--model", "haiku", "--tools", "",
                                   "--no-session-persistence", "--output-format", "json"],
                                  input="Reply with the word ready.", capture_output=True,
                                  text=True, timeout=90, cwd=os.path.expanduser("~"))
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"ok": False, "says": "Claude Code did not answer (%s)" % type(e).__name__}
        if proc.returncode != 0:
            return {"ok": False, "says": "Claude Code stopped with an error. Run claude in Terminal to see why."}
        return {"ok": True, "says": "Claude Code answered in %.0f seconds" % (time.time() - t0)}
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    try:
        ask("Return ok true.", schema=schema, timeout=120, model="haiku", c=c)
    except LLMError as e:
        says = str(e)
        if c.get("preset") == "ollama" and "404" in says:
            says = "Ollama doesn't have %s. Run: ollama pull %s   or type a model you have." % (c["model"], c["model"])
        return {"ok": False, "says": says}
    return {"ok": True, "says": "%s answered in %.1f seconds" % (summary()["label"], time.time() - t0)}
