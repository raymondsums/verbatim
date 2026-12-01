"""Where your jobs come from, beyond the job lists that take a search.

- Companies: a company's job board (Greenhouse, Lever, Ashby, Workday,
  SmartRecruiters and the rest). Added by pasting a careers page or a
  posting link, by name, or from the starting list the setup page builds
  for your field. Saved in data/boards_extra.json, the same list the
  watcher already reads.
- Job sites: any RSS feed of jobs (data/sources.json), read like one
  board whose postings carry their own company.

The starting list: from your answers, the model names well known
employers for your field and places, and each one's board is looked up.
A company whose board can't be found is listed as "not found" so you can
paste its careers page instead.
"""

import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from jobs import boards as B
from jobs.common import DATA_DIR, normalize

SITES_PATH = os.path.join(DATA_DIR, "sources.json")
STATE = {"running": False, "done": 0, "total": 0, "found": [], "missed": []}
_lock = threading.Lock()


def _read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def companies():
    out = []
    for b in _read(B.BOARDS_EXTRA_PATH, {}).get("boards", []):
        if b.get("ats") and b.get("slug"):
            out.append({"name": b.get("employer") or b["slug"], "ats": b["ats"],
                        "slug": b["slug"], "from": b.get("from") or "you"})
    return out


def sites():
    return [s for s in _read(SITES_PATH, {}).get("sites", []) if s.get("url")]


def _add_board(name, ats, slug, src):
    B.ensure_extra()
    with _lock:
        data = _read(B.BOARDS_EXTRA_PATH, {"boards": []})
        rows = data.setdefault("boards", [])
        if any((r.get("ats"), (r.get("slug") or "").lower()) == (ats, slug.lower()) for r in rows):
            return False
        rows.append({"employer": name, "ats": ats, "slug": slug,
                     "added": time.strftime("%Y-%m-%d"), "from": src})
        _write(B.BOARDS_EXTRA_PATH, data)
    return True


def remove_company(ats, slug):
    with _lock:
        data = _read(B.BOARDS_EXTRA_PATH, {"boards": []})
        data["boards"] = [r for r in data.get("boards", [])
                          if (r.get("ats"), r.get("slug")) != (ats, slug)]
        _write(B.BOARDS_EXTRA_PATH, data)


_ATS_IN_PAGE = re.compile(
    r"https?://(?:job-boards\.|boards\.)?greenhouse\.io/[^\s\"'<>]+|https?://jobs\.lever\.co/[^\s\"'<>]+|"
    r"https?://jobs\.ashbyhq\.com/[^\s\"'<>]+|https?://[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/[^\s\"'<>]+|"
    r"https?://(?:jobs|careers)\.smartrecruiters\.com/[^\s\"'<>]+|https?://apply\.workable\.com/[^\s\"'<>]+|"
    r"https?://boards\.greenhouse\.io/embed/job_board\?for=[a-z0-9_-]+", re.I)


def board_in(url):
    """(ats, slug) for a link to a board or posting, or for a careers page
    that links to one. None when no board can be read from it."""
    found = B.board_from_url(url)
    if found:
        return found
    m = re.search(r"greenhouse\.io/([a-z0-9_-]+)/?$", url or "", re.I) or \
        re.search(r"jobs\.(lever\.co|ashbyhq\.com)/([^/?#]+)/?$", url or "", re.I)
    if m:
        if "greenhouse" in url:
            return "greenhouse", m.group(1)
        return ("lever" if "lever" in m.group(1) else "ashby"), m.group(2)
    wd = re.search(r"//([a-z0-9_-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)", url or "", re.I)
    if wd:
        return "workday", "|".join(wd.groups())
    if not re.match(r"^https?://", url or ""):
        return None
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0 Verbatim"})
        body = r.text[:800000]
    except requests.RequestException:
        return None
    for link in _ATS_IN_PAGE.findall(body):
        m = re.search(r"embed/job_board\?for=([a-z0-9_-]+)", link, re.I)
        if m:
            return "greenhouse", m.group(1)
        got = board_in(link) if link != url else None
        if got:
            return got
    return None


def add_company(text):
    """Add from a link or a name. {"ok", "name", "says"}."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "says": "Paste a careers page link or a company name"}
    if re.match(r"^https?://", text):
        got = board_in(text)
        if not got:
            return {"ok": False, "says": "No job board found on that page. Try a link to one of its job postings."}
        ats, slug = got
        name = slug.split("|")[0].replace("-", " ").title()
        added = _add_board(name, ats, slug, "you")
        return {"ok": True, "name": name, "says": ("Added %s" % name) if added else "Already on your list"}
    hit = find(text)
    if not hit:
        return {"ok": False, "says": "Couldn't find a job board for %s. Paste its careers page link instead." % text}
    added = _add_board(text, hit["ats"], hit["slug"], "you")
    return {"ok": True, "name": text, "says": ("Added %s" % text) if added else "Already on your list"}


def find(name, url=""):
    """A board for this company that answers with postings, or None. A
    careers link is tried first, then guesses from the name."""
    if url:
        got = board_in(url)
        if got and answers(*got):
            return {"ats": got[0], "slug": got[1], "verified": True}
    key = normalize(name)
    if not key:
        return None
    hit = B.find(key, {"name": name})
    if hit and hit.get("verified"):
        return hit
    return B.find_workday(key, {"name": name})


def answers(ats, slug):
    """Does this board read back as postings?"""
    from jobs import watch
    if ats == "workday":
        # One small search, not the whole board.
        try:
            host, tenant, site = watch._workday_base(slug)
            r = watch.session().post("%s/wday/cxs/%s/%s/jobs" % (host, tenant, site), timeout=20,
                                     json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
            return r.status_code == 200 and "jobPostings" in r.text
        except Exception:
            return False
    fn = watch.FETCH.get(ats)
    if not fn:
        return False
    try:
        return isinstance(fn(slug), list)
    except Exception:
        return False


def add_site(url, name=""):
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        return {"ok": False, "says": "Paste the feed link, starting with https://"}
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0 Verbatim"})
        ok = r.status_code == 200 and "<item" in r.text
    except requests.RequestException:
        ok = False
    if not ok:
        return {"ok": False, "says": "That link isn't a job feed Verbatim can read (it needs RSS)"}
    with _lock:
        data = _read(SITES_PATH, {"sites": []})
        if any(s.get("url") == url for s in data.get("sites", [])):
            return {"ok": True, "says": "Already on your list"}
        name = name or re.sub(r"^www\.", "", url.split("/")[2])
        data.setdefault("sites", []).append({"name": name, "url": url})
        _write(SITES_PATH, data)
    return {"ok": True, "says": "Added %s" % name}


def remove_site(url):
    with _lock:
        data = _read(SITES_PATH, {"sites": []})
        data["sites"] = [s for s in data.get("sites", []) if s.get("url") != url]
        _write(SITES_PATH, data)


# ── The starting list for your field

SUGGEST_SYSTEM = """You help a job seeker find employers to watch. From what
they want, name well known employers that hire for these roles in these
places (or remotely, when they said remote). Mix big and mid-size
employers. No staffing agencies and no job boards.

For each, the name as the company calls itself, and careers_url: the link
to the page that lists its open jobs, when you know it. When the company
uses Workday, Greenhouse, Lever, Ashby, SmartRecruiters or Workable, give
that link (for example https://company.wd1.myworkdayjobs.com/External).
Leave careers_url empty when you are not sure."""

SUGGEST_SCHEMA = {"type": "object", "properties": {
    "companies": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "careers_url": {"type": "string"}},
        "required": ["name", "careers_url"]}}}, "required": ["companies"]}


def suggest(answers, n=15):
    """Employer names for the starting list, from the model."""
    from jobs import fit
    want = "Roles: %s\nLevel: %s\nWhere: %s%s\nField: %s" % (
        ", ".join(answers.get("titles") or []), answers.get("level") or "",
        ", ".join(answers.get("cities") or []),
        " (remote is fine)" if answers.get("where") in ("remote", "both") else "",
        answers.get("field") or "")
    res = fit.cli(want + "\n\nName up to %d employers." % n, SUGGEST_SYSTEM, SUGGEST_SCHEMA)
    out = [{"name": c, "careers_url": ""} for c in answers.get("dream_companies") or []]
    for c in res.get("companies") or []:
        if isinstance(c, dict) and str(c.get("name") or "").strip():
            out.append({"name": c["name"].strip()[:60], "careers_url": str(c.get("careers_url") or "").strip()})
    seen, uniq = set(), []
    for c in out:
        k = normalize(c["name"])
        if k and k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def build_starting_list(answers, names=None, log=print):
    """Look up each employer's board, in the background. STATE has progress."""
    with _lock:
        if STATE["running"]:
            return False
        STATE.update(running=True, done=0, total=0, found=[], missed=[], error="")

    def go():
        try:
            todo = [{"name": n, "careers_url": ""} for n in names] if names is not None else suggest(answers)
            have = {normalize(c["name"]) for c in companies()}
            todo = [c for c in todo if normalize(c["name"]) not in have]
            STATE["total"] = len(todo)

            def one(c):
                name = c["name"]
                try:
                    hit = find(name, c.get("careers_url") or "")
                except Exception:
                    hit = None
                if hit:
                    _add_board(name, hit["ats"], hit["slug"], "starter")
                    STATE["found"].append(name)
                else:
                    STATE["missed"].append(name)
                STATE["done"] += 1

            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(one, todo))
            # Job boards turn away bursts now and then: the misses get one
            # more try each, one at a time.
            again = [c for c in todo if c["name"] in STATE["missed"]]
            if again:
                time.sleep(5)
                for c in again:
                    try:
                        hit = find(c["name"], c.get("careers_url") or "")
                    except Exception:
                        hit = None
                    if hit:
                        _add_board(c["name"], hit["ats"], hit["slug"], "starter")
                        STATE["missed"].remove(c["name"])
                        STATE["found"].append(c["name"])
        except Exception as e:
            STATE["error"] = str(e)[:200]
            log("starting list failed: %s" % e)
        finally:
            STATE["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True


def feed_boards():
    """Job sites as boards for the watcher."""
    return [{"employer": normalize(s["name"]), "name": s["name"], "ats": "rss",
             "slug": s["url"], "verified": True, "source": "your sites"} for s in sites()]
