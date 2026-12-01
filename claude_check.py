"""Is Claude Code ready: installed, and signed in. For the setup page.

Only `claude --version` and `claude auth status` are run. From the status
only four fields are kept (signed in, how, which plan, which provider);
the email, org and anything about the login itself are dropped on the
spot. The login is never read, copied or stored, and sign-in only ever
happens in `claude` itself.
"""

import json
import os
import shutil
import subprocess
import time

from claude_cli import find_claude

KEEP = ("loggedIn", "authMethod", "subscriptionType", "apiProvider")
_cache = {}

NOT_FOUND = ("Claude Code isn't installed, or Terminal can't find it. Install it with "
             "curl -fsSL https://claude.ai/install.sh | bash then open a new Terminal "
             "window and run claude once to sign in.")
NOT_SIGNED_IN = "Claude Code is installed but not signed in. Open Terminal, run claude, and sign in."


def status(force=False):
    """{"ok", "installed", "version", "signed_in", "billing", "says", "fix"}."""
    hit = _cache.get("s")
    if hit and not force and time.time() - hit[0] < 20:
        return hit[1]
    out = {"ok": False, "installed": False, "version": "", "signed_in": False,
           "billing": "", "says": "", "fix": ""}
    exe = find_claude()
    if exe == "claude" and not shutil.which("claude"):
        out.update(says="Not found", fix=NOT_FOUND)
        _cache["s"] = (time.time(), out)
        return out
    try:
        v = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20)
        out["installed"] = v.returncode == 0
        out["version"] = (v.stdout or "").strip().split(" ")[0][:20]
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not out["installed"]:
        out.update(says="Not found", fix=NOT_FOUND)
        _cache["s"] = (time.time(), out)
        return out
    info = {}
    try:
        a = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True,
                           timeout=20)
        raw = json.loads(a.stdout or "{}")
        info = {k: raw.get(k) for k in KEEP}
        del raw
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    out["signed_in"] = bool(info.get("loggedIn"))
    out["billing"] = billing(info, os.environ)
    if not out["signed_in"]:
        out.update(says="Installed, not signed in", fix=NOT_SIGNED_IN)
    else:
        out.update(ok=True, says="Signed in, version %s" % out["version"])
    _cache["s"] = (time.time(), out)
    return out


# How Claude Code signs in, as `claude auth status` names it. A subscription
# login, whether through the browser or an OAuth token (a setup-token or
# CLAUDE_CODE_OAUTH_TOKEN), bills the plan. Only an API key bills per use.
_API_KEY_METHODS = ("api_key", "apikey", "api key", "anthropic_api_key", "console")


def billing(info, env=None):
    """Which billing Claude Code uses, in plain words, from the four kept
    fields of `claude auth status` and the environment."""
    env = os.environ if env is None else env
    if env.get("ANTHROPIC_API_KEY"):
        # In -p mode a key in the environment wins over the plan.
        return "An ANTHROPIC_API_KEY in your environment, not your plan"
    method = str(info.get("authMethod") or "").strip().lower()
    plan = str(info.get("subscriptionType") or "").strip()
    if method in _API_KEY_METHODS or "api_key" in method or "apikey" in method:
        return "API billing (an API key in Claude Code's settings)"
    if plan:
        return "Your Claude %s plan" % plan.capitalize()
    if method or info.get("loggedIn"):
        return "Your Claude subscription"
    return ""
