"""The setup wizard and the checklist behind it (/setup).

Each step has its own address (/setup/model, /setup/resume,
/setup/review/1 to 4, /setup/job, /setup/sources, /setup/matches), so
refresh and Back work. The checklist (/setup/check) has one row per part,
green or red with one plain fix. It is the troubleshooting page later:
open /setup/check any time.
"""

import json
import os
import platform
import subprocess
import tempfile
import threading
import time

from flask import Blueprint, jsonify, request, send_file, send_from_directory

import claude_check
import llm
import onboard

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LABEL = "com.verbatim.server"
bp = Blueprint("setup", __name__)

_state = {"extension": None, "pdf": None, "llm_test": None, "update": None}
_jobs = {"resume": {}, "matches": {}}


def _err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


# ── Pages

@bp.get("/setup")
@bp.get("/setup/<path:step>")
def setup_page(step=""):
    if step.startswith("shots/"):
        return setup_shots(step[6:])
    return send_file(os.path.join(BASE_DIR, "setup.html"))


@bp.get("/extension-help")
def extension_page():
    return send_file(os.path.join(BASE_DIR, "extension-help.html"))


@bp.get("/setup/shots/<path:name>")
def setup_shots(name):
    return send_from_directory(os.path.join(BASE_DIR, "docs", "setup"), name)


# ── Checklist

def _manifest_version():
    try:
        with open(os.path.join(BASE_DIR, "extension", "manifest.json")) as f:
            return json.load(f).get("version", "")
    except (OSError, ValueError):
        return ""


def _starts_at_login():
    """Is there a start-at-login entry for this folder's server?"""
    label = os.environ.get("VERBATIM_LABEL") or LABEL
    path = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % label) \
        if platform.system() == "Darwin" else os.path.expanduser("~/.config/systemd/user/verbatim.service")
    try:
        with open(path, encoding="utf-8") as f:
            return BASE_DIR in f.read()
    except OSError:
        return False


def pdf_check(force=False):
    hit = _state["pdf"]
    if hit and not force and time.time() - hit[0] < 600:
        return hit[1]
    from pdf import PdfError, _chrome_print, find_chrome
    out = {"ok": False, "says": "", "fix": ""}
    exe = find_chrome()
    if not os.path.exists(exe):
        out.update(says="Chrome not found", fix="Install Google Chrome. Verbatim uses it to make PDFs, "
                   "even if you browse with Arc or Brave.")
    else:
        d = tempfile.mkdtemp()
        try:
            _chrome_print("<p>Verbatim PDF check</p>", os.path.join(d, "check.pdf"))
            out.update(ok=True, says="Makes PDFs with %s" % os.path.basename(exe))
        except PdfError as e:
            out.update(says="PDF making failed", fix="Open Chrome once, then refresh this page. (%s)" % str(e)[:120])
    _state["pdf"] = (time.time(), out)
    return out


def _model_row():
    s = llm.summary()
    if s["provider"] == llm.DEFAULT:
        st = claude_check.status()
        row = {"id": "model", "name": "AI model", "ok": st["ok"],
               "says": "Claude Code. %s" % (st["says"] if st["ok"] else st["says"]),
               "fix": st["fix"], "detail": ("Billing: %s" % st["billing"]) if st["billing"] else ""}
    else:
        t = _state["llm_test"]
        ok = bool(t and t.get("ok") and t.get("for") == s)
        row = {"id": "model", "name": "AI model", "ok": ok,
               "says": "%s%s" % (s["label"], (", " + s["model"]) if s["model"] else ""),
               "fix": "" if ok else (t["says"] if t and t.get("for") == s and not t.get("ok")
                                     else "Press Test connection below."),
               "detail": ("Key %s" % s["key"]) if s["key"] else ""}
    return row


def _extension_row():
    seen = _state["extension"]
    disk = _manifest_version()
    if not seen or time.time() - seen["at"] > 15 * 60:
        return {"id": "extension", "name": "Browser extension", "ok": False,
                "says": "Not connected", "fix": "Add the extension. The steps are on the next page.",
                "link": "/extension-help"}
    if seen.get("version") and disk and seen["version"] != disk:
        return {"id": "extension", "name": "Browser extension", "ok": False,
                "says": "Connected, running %s" % seen["version"],
                "fix": "A newer copy (%s) is on disk. Open your extensions page and press reload on Verbatim." % disk,
                "link": "/extension-help#update"}
    return {"id": "extension", "name": "Browser extension", "ok": True,
            "says": "Connected, version %s" % seen.get("version", "")}


def _notes_row():
    """Where saved answers go: the notes folder, or an Obsidian vault when
    .env points at one."""
    import answers
    where = answers.VAULT_DIR
    vault = bool(os.environ.get("OBSIDIAN_VAULT"))
    ok = os.path.isdir(where) or bool(os.environ.get("OBSIDIAN_API_KEY"))
    return {"id": "obsidian", "name": "Saved answers", "ok": ok, "optional": True,
            "says": ("Kept in your Obsidian vault" if vault else "Kept in Verbatim's notes folder")
            if ok else "Folder not found",
            "fix": "" if ok else "Set OBSIDIAN_VAULT in .env to your vault folder, or remove it to use the notes folder."}


def checklist():
    from jobs import search
    rows = [_model_row(),
            {"id": "server", "name": "Verbatim server", "ok": True,
             "says": "Running" + (", starts at login" if _starts_at_login() else ""),
             "detail": "" if _starts_at_login() else "It stops when you restart your computer. Run ./setup to start it at login."},
            _extension_row()]
    pdf = pdf_check()
    rows.append({"id": "pdf", "name": "PDF making", "ok": pdf["ok"], "says": pdf["says"], "fix": pdf["fix"]})
    has_profile = bool(onboard.load_profile().get("name"))
    done = has_profile and onboard.has_master()
    rows.append({"id": "resume", "name": "Your resume", "ok": done, "optional": not done,
                 "says": "Profile and master content saved" if done
                 else "Not added yet. Tailoring and filling forms need it.",
                 "link": "" if done else "/setup/resume", "link_text": "Add resume", "step": "resume"})
    a = search.load()
    rows.append({"id": "job", "name": "What job you want", "ok": a is not None,
                 "says": (", ".join((a or {}).get("titles") or [])[:80] or "Set") if a else "Not set yet",
                 "fix": "" if a else "Answer a few questions in setup.", "link": "" if a else "/setup/job",
                 "link_text": "Answer them", "step": "job"})
    rows.append(_notes_row())
    up = _state["update"]
    return {"rows": rows, "update": up[1] if up else None, "system": platform.system(),
            "port": request.host.split(":")[-1] if request else ""}


@bp.get("/api/setup/status")
def api_status():
    if request.args.get("fresh"):
        claude_check.status(force=True)
        pdf_check(force=True)
    return jsonify(checklist())


# ── The extension says hello on start and every few minutes

@bp.post("/api/extension/hello")
def api_hello():
    d = request.get_json(silent=True) or {}
    _state["extension"] = {"at": time.time(), "version": str(d.get("version") or "")[:20]}
    up = _state["update"]
    return jsonify({"ok": True, "onDisk": _manifest_version(),
                    "update": up[1] if up else None})


# ── Updates: a new install checks its git remote twice a day

def update_check():
    """A download made with git checks its remote for a newer version."""
    if not os.path.isdir(os.path.join(BASE_DIR, ".git")):
        return None
    try:
        subprocess.run(["git", "fetch", "--quiet"], cwd=BASE_DIR, timeout=60, capture_output=True)
        r = subprocess.run(["git", "rev-list", "--count", "HEAD..@{u}"], cwd=BASE_DIR, timeout=10,
                           capture_output=True, text=True)
        behind = int((r.stdout or "0").strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    val = {"behind": behind, "how": "In Terminal: cd %s && ./update" % BASE_DIR} if behind else None
    _state["update"] = (time.time(), val)
    return val


def _update_loop():
    while True:
        update_check()
        time.sleep(12 * 3600)


def _watch_agent():
    """Is the job check already run by its own LaunchAgent (the older
    setup in the README)?"""
    return os.path.exists(os.path.expanduser("~/Library/LaunchAgents/com.verbatim.watch.plist"))


def _watch_loop():
    """The job check runs here, about every four hours in the daytime, so
    ./setup needs no second background service."""
    from jobs import search, watch
    while True:
        time.sleep(600)
        try:
            if search.load() is None or _watch_agent() or not 8 <= time.localtime().tm_hour < 20:
                continue
            con = watch.db()
            last = con.execute("SELECT MAX(started) FROM runs").fetchone()[0]
            con.close()
            if last and time.time() - time.mktime(time.strptime(last, "%Y-%m-%dT%H:%M:%S")) < 4 * 3600:
                continue
            watch.run(notify=False, log=lambda *_: None)
        except Exception:
            pass


def start_background():
    threading.Thread(target=_update_loop, daemon=True).start()
    threading.Thread(target=_watch_loop, daemon=True).start()


# ── Settings

@bp.get("/api/setup/state")
def api_state():
    """Has a profile and master content (the app shows an Add your resume
    strip until it does)."""
    return jsonify({"has_profile": bool(onboard.load_profile().get("name")) and onboard.has_master()})


# ── Which model

@bp.get("/api/setup/llm")
def api_llm():
    return jsonify({"current": llm.summary(), "providers": llm.PROVIDERS, "presets": llm.PRESETS})


@bp.post("/api/setup/llm")
def api_llm_save():
    d = request.get_json(silent=True) or {}
    key = d.get("key")
    if isinstance(key, str) and key.startswith("****"):
        key = None                      # the masked value came back unchanged
    try:
        llm.save_choice(d.get("provider"), model=d.get("model") or "", base_url=d.get("base_url") or "",
                        preset=d.get("preset") or "", key=key if isinstance(key, str) else None)
    except ValueError as e:
        return _err(str(e))
    _state["llm_test"] = None
    return jsonify({"ok": True, "current": llm.summary()})


@bp.post("/api/setup/llm/test")
def api_llm_test():
    res = llm.test_connection()
    res["for"] = llm.summary()
    _state["llm_test"] = res
    return jsonify({"ok": res["ok"], "says": res["says"]})


# ── Resume

def _parse_job(name, data, text):
    job = _jobs["resume"]
    try:
        if text is None:
            text, _ = onboard.text_of(name, data)
        parsed = onboard.parse(text)
        onboard.save_draft(parsed, text)
        job.update(state="done")
    except onboard.OnboardError as e:
        job.update(state="error", error=str(e))
    except Exception as e:
        msg = str(e)
        if "claude" in msg.lower() or isinstance(e, llm.LLMError):
            msg = "The AI model didn't answer: %s" % msg[:160]
        job.update(state="error", error=msg[:240])


@bp.post("/api/setup/resume")
def api_resume():
    if _jobs["resume"].get("state") == "reading":
        return _err("Already reading a resume")
    text = None
    f = request.files.get("file")
    if f:
        data = f.read(10 * 1024 * 1024)
        name = f.filename or ""
        # Fail fast on a scan or a bad file, before the model is asked.
        try:
            text, _ = onboard.text_of(name, data)
        except onboard.OnboardError as e:
            return _err(str(e))
    else:
        text = ((request.get_json(silent=True) or {}).get("text") or request.form.get("text") or "").strip()
        if len(text) < 200:
            return _err("Paste the whole resume, or drop in the file")
        name, data = "pasted.txt", b""
    _jobs["resume"] = {"state": "reading", "started": time.time()}
    threading.Thread(target=_parse_job, args=(name, data, text), daemon=True).start()
    return jsonify({"ok": True, "state": "reading"})


@bp.get("/api/setup/resume")
def api_resume_status():
    job = dict(_jobs["resume"])
    draft = onboard.load_draft() if job.get("state") in (None, "done") else None
    if draft:
        job["state"] = "done"
        parsed = draft["parsed"]
        job["parsed"] = parsed
        job["text"] = draft["text"]
        vals = {k: ((parsed.get("contact") or {}).get(k) or {}).get("value", "") for k in onboard.CONTACT_KEYS}
        job["conflicts"] = onboard.conflicts("contact", vals)
        master, added = onboard.merge_master(parsed)
        job["master"] = master
        job["master_added"] = added
        job["master_exists"] = os.path.exists(onboard.MASTER_PATH)
    return jsonify(job)


@bp.post("/api/setup/section")
def api_section():
    d = request.get_json(silent=True) or {}
    sec = d.get("section")
    try:
        if sec == "master":
            text = d.get("text") or ""
            if len(text.strip()) < 50:
                return _err("The master content is empty")
            onboard.save_master(text)
            return jsonify({"ok": True})
        changed = onboard.save_section(sec, d.get("values") or {}, d.get("keep"))
    except onboard.OnboardError as e:
        return _err(str(e))
    return jsonify({"ok": True, "changed": changed})


# ── What job you want

@bp.get("/api/setup/search")
def api_search():
    from jobs import search
    a = search.load()
    if a:
        return jsonify({"answers": a, "saved": True})
    draft = onboard.load_draft() or {}
    job = (draft.get("parsed") or {}).get("job") or {}
    loc = onboard.load_profile().get("location") or ""
    return jsonify({"saved": False, "answers": search.clean({
        "titles": job.get("titles"), "also_titles": job.get("also_titles"), "level": job.get("level"),
        "years": job.get("years"), "summary": job.get("summary"), "field": job.get("field"),
        "tags": job.get("tags"), "cities": [loc] if loc else [], "where": "both"})})


@bp.post("/api/setup/search")
def api_search_save():
    from jobs import search
    try:
        a = search.save(request.get_json(silent=True) or {})
    except ValueError as e:
        return _err(str(e))
    return jsonify({"ok": True, "answers": a})


# ── Where jobs come from

@bp.get("/api/setup/sources")
def api_sources():
    from jobs import sources
    st = dict(sources.STATE)
    from jobs import watch
    try:
        on = [{"name": n, "count": c} for n, c in watch.source_summary()]
    except Exception:
        on = []
    return jsonify({"companies": sources.companies(), "sites": sources.sites(), "building": st, "on": on})


@bp.post("/api/setup/sources/start")
def api_sources_start():
    from jobs import search, sources
    a = search.load()
    if not a:
        return _err("Answer what job you want first")
    started = sources.build_starting_list(a)
    return jsonify({"ok": True, "started": started})


@bp.post("/api/setup/sources/add")
def api_sources_add():
    from jobs import sources
    d = request.get_json(silent=True) or {}
    if d.get("kind") == "site":
        r = sources.add_site(d.get("text") or "")
    else:
        r = sources.add_company(d.get("text") or "")
    return jsonify(r), (200 if r["ok"] else 400)


@bp.post("/api/setup/sources/remove")
def api_sources_remove():
    from jobs import sources
    d = request.get_json(silent=True) or {}
    if d.get("kind") == "site":
        sources.remove_site(d.get("url") or "")
    else:
        sources.remove_company(d.get("ats") or "", d.get("slug") or "")
    return jsonify({"ok": True})


# ── The first matches: poll the sources once, score the newest, show the top

FIRST_SCORE = 16
QUICK_BOARDS = 40


def _quick(boards):
    """The first pass: your own companies and sites, the starting list for
    your field, the job lists that take your titles as a search, and a
    slice of the shipped boards. Everything else follows in the second."""
    mine = [b for b in boards if b.get("source") in ("your list", "your sites")
            or b.get("ats") in ("himalayas", "wwr", "rss", "yc")]
    rest = [b for b in boards if b not in mine and b.get("ats") in ("greenhouse", "lever", "ashby", "workday")]
    return mine + rest[:QUICK_BOARDS]


def _matches_job():
    """Two passes, so the first matches show in a minute or two while the
    full check (every board, a few thousand requests) keeps going."""
    from jobs import watch
    job = _jobs["matches"]
    quiet = lambda *_: None
    try:
        for n, (pick, step) in enumerate(((_quick, "Checking your companies and a first set of boards"),
                                          (None, "Checking every other board. Matches show as they come in."))):
            job.update(step=step, stage=n + 1)
            # The first pass reads only the first few pages of big boards.
            watch.WORKDAY_TITLE_MAX = 60 if n == 0 else 200
            res = watch.run(notify=False, score=False, log=quiet, pick=pick)
            for _ in range(240):
                if res is not None:
                    break
                time.sleep(5)            # another check was running: wait for it
                res = watch.run(notify=False, score=False, log=quiet, pick=pick)
            con = watch.db()
            open_n = con.execute("SELECT COUNT(*) FROM jobs WHERE closed IS NULL").fetchone()[0]
            job.update(found=open_n, step=("Found %d jobs so far. Sorting the newest by fit." % open_n)
                       if n == 0 else "Found %d jobs in all. Sorting the newest by fit." % open_n)
            watch.score_pending(con, log=quiet, limit=FIRST_SCORE)
            con.close()
            job["shown"] = True
        job.update(state="done", step="Done")
    except Exception as e:
        job.update(state="error", error=str(e)[:240])


@bp.post("/api/setup/matches")
def api_matches_start():
    if _jobs["matches"].get("state") == "running":
        return jsonify({"ok": True, "state": "running"})
    _jobs["matches"] = {"state": "running", "step": "Starting", "started": time.time()}
    threading.Thread(target=_matches_job, daemon=True).start()
    return jsonify({"ok": True, "state": "running"})


@bp.get("/api/setup/matches")
def api_matches():
    from jobs import watch
    job = dict(_jobs["matches"])
    if job.get("state") in ("done", None) or job.get("shown"):
        rows = [j for j in watch.list_jobs("all", limit=60) if j.get("tier")]
        job["jobs"] = [{k: j.get(k) for k in ("id", "company", "title", "location", "url", "tier",
                                               "tier_label", "score", "reason", "age")} for j in rows[:5]]
    return jsonify(job)


@bp.get("/api/setup/where")
def api_where():
    """This install's folder, for the paths shown on the help pages."""
    return jsonify({"dir": BASE_DIR})
