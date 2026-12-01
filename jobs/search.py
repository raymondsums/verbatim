"""What job you want: your answers from the setup page, in one place.

Saved in data/job_search.json. The setup page's job step writes it, and
the job board's preferences drawer edits the titles and cities. On every
save the parts the watcher reads (roles, exclude, cities, remote, level,
contract) are written into jobs/config.json too, so the watcher, the
title test and the job lists that take a search all follow your answers.
The rest feeds the fit prompt: a line about you, must-haves,
deal-breakers, dream companies and whether you need sponsorship.

    {"titles": ["Registered Nurse"], "also_titles": ["RN", "Staff Nurse"],
     "avoid_titles": ["travel"], "level": "mid", "years": 6,
     "summary": "Registered nurse with 6 years in acute care",
     "where": "both", "cities": ["Sacramento"], "country": "US",
     "must_haves": [], "deal_breakers": ["night shift only"],
     "dream_companies": ["Example Health"], "sponsorship": null,
     "tags": ["hospital", "clinic", ...]}

No file: nothing changes. jobs/config.json alone sets the search, the way
it always has.
"""

import json
import os
import re
import tempfile

from jobs import common as _common
from jobs.common import DATA_DIR

PATH = os.path.join(DATA_DIR, "job_search.json")

LEVELS = ("junior", "mid", "senior", "lead", "manager", "director")
WHERE = ("cities", "remote", "both")

LEVEL_FIT = {
    "junior": "junior and entry level roles fit, mid level can fit when the skills are a close match",
    "mid": "mid level roles fit, junior and senior can fit when the work is a close match",
    "senior": "senior and lead roles fit, staff can fit when the domain is a close match",
    "lead": "lead, staff and senior roles fit, principal can fit when the domain is a close match",
    "manager": "manager roles fit, senior and lead can fit when the domain is a close match",
    "director": "director and head roles fit, senior manager can fit when the domain is a close match",
}

# Used when the setup step could not suggest tags for the field.
DEFAULT_TAGS = ["startup", "big company", "nonprofit", "government", "healthcare",
                "education", "finance", "retail", "tech", "consumer", "enterprise",
                "manufacturing"]


_CACHE = {}


def _path():
    return os.environ.get("VERBATIM_JOB_SEARCH") or PATH


def load():
    """The answers, or None when setup has not been done. Read again only
    when the file changes, since the title test asks per posting."""
    path = _path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _CACHE.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as f:
            a = json.load(f)
        a = a if isinstance(a, dict) and a.get("titles") else None
    except (OSError, ValueError):
        a = None
    _CACHE[path] = (mtime, a)
    return a


def _list(v, n=30, size=80):
    if isinstance(v, str):
        v = re.split(r"[\n,;]+", v)
    out = []
    for x in v or []:
        x = re.sub(r"\s+", " ", str(x)).strip()[:size]
        if x and x.lower() not in [o.lower() for o in out]:
            out.append(x)
    return out[:n]


def clean(a):
    """Answers from the page, trimmed to what is allowed."""
    a = dict(a or {})
    out = {
        "titles": _list(a.get("titles"), 10),
        "also_titles": _list(a.get("also_titles"), 20),
        "avoid_titles": _list(a.get("avoid_titles"), 20),
        "level": a.get("level") if a.get("level") in LEVELS else "mid",
        "years": None,
        "summary": re.sub(r"\s+", " ", str(a.get("summary") or "")).strip()[:300],
        "field": re.sub(r"\s+", " ", str(a.get("field") or "")).strip()[:60],
        "where": a.get("where") if a.get("where") in WHERE else "both",
        "cities": _list(a.get("cities"), 40, 60),
        "country": (str(a.get("country") or "US").strip() or "US")[:40],
        "must_haves": _list(a.get("must_haves"), 10, 120),
        "deal_breakers": _list(a.get("deal_breakers"), 10, 120),
        "dream_companies": _list(a.get("dream_companies"), 30, 80),
        "sponsorship": a.get("sponsorship") if a.get("sponsorship") in (True, False) else None,
        "tags": [t.lower() for t in _list(a.get("tags"), 20, 30)],
    }
    try:
        y = float(a.get("years"))
        out["years"] = int(y) if 0 <= y < 60 else None
    except (TypeError, ValueError):
        pass
    # Keys a hand-written file may carry are kept as they are.
    out["full_time_only"] = a.get("full_time_only", True) is not False
    for k in ("prompt",):
        if k in a:
            out[k] = a[k]
    return out


def save(a):
    a = clean(a)
    if not a["titles"]:
        raise ValueError("Add at least one job title")
    if a["where"] != "remote" and not a["cities"]:
        raise ValueError("Add a city, or pick remote")
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(a, f, indent=1)
    os.replace(tmp, path)
    sync_config(a)
    return a


# ── jobs/config.json follows the answers

# YC's role pages, by words in your titles. A title with none of these
# reads no YC pages.
YC_ROLES = (("design", "designer"), ("engineer", "software-engineer"),
            ("developer", "software-engineer"), ("product manager", "product-manager"),
            ("sales", "sales"), ("account executive", "sales"), ("marketing", "marketing"),
            ("recruit", "recruiting"), ("operations", "operations"),
            ("data scientist", "science"), ("support", "support"))


def is_design(a):
    return any("design" in t.lower() for t in (a or {}).get("titles") or [])


def yc_role(a):
    text = " ".join((a or {}).get("titles") or []).lower()
    return next((role for word, role in YC_ROLES if word in text), "")


def config_path():
    return os.environ.get("VERBATIM_JOB_CONFIG") or _common.CONFIG_PATH


def sync_config(a):
    """Write the watcher's part of the answers into jobs/config.json. Keys
    you set by hand that the answers do not cover are kept. A new
    config.json also turns on every job source that takes a search (HN's
    thread stays off: reading it takes many model calls on your plan)."""
    path = config_path()
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        cfg = cfg if isinstance(cfg, dict) else {}
        new = False
    except (OSError, ValueError):
        cfg, new = {}, True
    where = a.get("where") or "both"
    exclude = list(a.get("avoid_titles") or [])
    if a.get("level") != "junior":
        exclude += ["intern", "internship"]
    cfg.update({
        "roles": phrases(a),
        "exclude": list(dict.fromkeys(exclude)),
        "cities": city_names(a.get("cities")) if where != "remote" else [],
        "allow_remote": where != "cities",
        "count_bare_united_states": where != "cities",
        "seniority": a.get("level") or "mid",
        "include_contract": not a.get("full_time_only", True),
    })
    if new:
        role = yc_role(a)
        cfg.update({
            "careers_sites": True, "company_sites": True,
            "yc_jobs": bool(role), "yc_role": role or "designer",
            "wwr_jobs": True, "wwr_category": "design" if is_design(a) else "all",
            "himalayas_jobs": True, "dribbble_jobs": is_design(a),
            "hn_jobs": False, "notify_mac": True,
        })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=1)
    os.replace(tmp, path)
    return cfg


# ── Titles

_JOIN = ((r"\bback[\s-]+end\b", "backend"), (r"\bfront[\s-]+end\b", "frontend"),
         (r"\bfull[\s-]+stack\b", "fullstack"), (r"\bdev[\s-]?ops\b", "devops"),
         (r"\bu\.?x\b", "ux"), (r"\bu\.?i\b", "ui"))
_STOP = {"senior", "sr", "junior", "jr", "lead", "staff", "principal", "i", "ii", "iii", "iv",
         "v", "1", "2", "3", "associate", "the", "of", "and", "a", "an", "for", "to", "in",
         "at", "with", "level", "entry", "mid", "remote", "hybrid", "onsite"}


def words(s):
    s = (s or "").lower()
    for pat, rep in _JOIN:
        s = re.sub(pat, rep, s)
    return [w for w in re.findall(r"[a-z0-9+#]+", s) if w not in _STOP]


def _has(phrase, title_words):
    w = words(phrase)
    if not w:
        return False
    tw = set(title_words)
    # Plurals count: "Engineers" is "Engineer".
    tw |= {x[:-1] for x in tw if x.endswith("s") and len(x) > 3}
    return all(x in tw for x in w)


def head(phrase):
    """"Registered Nurse, Medical-Surgical/Telemetry" -> "Registered Nurse":
    the job name without the unit or specialty after it."""
    return re.split(r"\s*(?:,|\(|/| - | \u2013 |:)\s*", phrase or "", maxsplit=1)[0].strip()


def phrases(a):
    """Every wording a posting title may match: titles, other wordings, and
    the plain job name at the head of each."""
    out = []
    for p in (a.get("titles") or []) + (a.get("also_titles") or []):
        for x in (p, head(p)):
            if x and len(words(x)) and x.lower() not in [o.lower() for o in out]:
                out.append(x)
    return out


def title_ok(title, a=None):
    """Is this posting title one of the jobs you said you want? None when
    there are no answers (jobs/config.json decides then)."""
    a = a if a is not None else load()
    if a is None:
        return None
    tw = words(title)
    for p in a.get("avoid_titles") or []:
        if _has(p, tw):
            return False
    if a.get("level") != "junior" and re.search(r"\bintern(ship)?s?\b", title or "", re.I):
        return False
    return any(_has(p, tw) for p in phrases(a))


# ── Place

def city_names(cities):
    """"Sacramento, CA" counts as "Sacramento"."""
    out = []
    for c in cities or []:
        c = c.split(",")[0].strip()
        if c and c not in out:
            out.append(c)
    return out


# ── Words for the fit prompt

def _join(items, word="or"):
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " " + word + " " + items[-1]


def prompt_parts(a):
    """Every slot of fit.SYSTEM_T and fit.SCORE_SYSTEM_T. A slot in
    a["prompt"] wins over the one worked out here."""
    titles = a.get("titles") or ["the job they named"]
    title = titles[0]
    level = a.get("level") or "mid"
    years = a.get("years")
    who = a.get("summary") or ("a %s %s%s" % (level, title, (" with about %d years" % years) if years else ""))
    tags = a.get("tags") or DEFAULT_TAGS
    p = {
        "who": "one person looking for %s roles" % _join(['"%s"' % t for t in titles[:3]]),
        "his": "their", "him": "them", "he_reads": "They read",
        "level_rule": "they are %s; %s" % (who[0].lower() + who[1:] if who.startswith(("A ", "An ")) else who,
                                           LEVEL_FIT.get(level, LEVEL_FIT["mid"])),
        "strong_rule": "the field and the core skills overlap clearly\n  with work they have actually done",
        "look_rule": "level is a step off, or the setting or domain is\n  new to them but the core work asked for is what they do",
        "stretch_rule": "two or more levels away, managing people when they\n  have not, a different line of work than %s" % _join(titles[:3]),
        "reason_example": '"Same level as you, close to your work at <one of their past employers>"',
        "gap_examples": '"a license or certificate",\n  "a tool or system", "people management"',
        "tags_rule": "- tags: 2 to 4 short lowercase tags for the kind of employer\n  or setting, picked from: %s." % ", ".join(
            '"%s"' % t for t in tags),
        "header": "THEIR BACKGROUND",
        "score_who": "one person whose",
        "sponsor_note": "Has sponsored work visas before.",
    }
    rules = []
    if a.get("must_haves"):
        rules.append("- They must have: %s. A posting that clearly lacks one is at most look."
                     % "; ".join(a["must_haves"]))
    if a.get("deal_breakers"):
        rules.append("- Deal-breakers: %s. A posting that clearly has one is stretch."
                     % "; ".join(a["deal_breakers"]))
    if a.get("sponsorship") is True:
        rules.append("- They need visa sponsorship. A posting that says it cannot sponsor is stretch,"
                     " and the reason says so.")
    p["extra"] = ("\n\nWhat they asked for:\n" + "\n".join(rules)) if rules else ""
    p.update({k: v for k, v in (a.get("prompt") or {}).items() if isinstance(v, str)})
    return p


def tags(a=None):
    a = a if a is not None else load()
    if a is None:
        return []
    return a.get("tags") or DEFAULT_TAGS


def sponsorship_on(a=None):
    a = a if a is not None else load()
    return bool(a and a.get("sponsorship") is True)


def dream_prefs(a=None):
    """Dream companies as preference lines, so they rank a step up."""
    a = a if a is not None else load()
    return ["more %s" % c for c in (a or {}).get("dream_companies") or []]


def queries(a=None, n=4):
    """Search words for the job lists that take a query (Himalayas)."""
    a = a if a is not None else load()
    if not a:
        return []
    return list(dict.fromkeys(head(t) or t for t in (a.get("titles") or []) + (a.get("also_titles") or [])))[:n]


def full_time_only(a=None):
    """Hide contract, temp and freelance roles. On unless you turn it off."""
    a = a if a is not None else load()
    return True if a is None else a.get("full_time_only", True) is not False


def board_queries(a=None):
    """The searches for boards that take one (Workday): up to three of your
    titles. Empty when there are no answers (config.json's first role is
    used then)."""
    a = a if a is not None else load()
    if a is None or not a.get("titles"):
        return []
    return list(dict.fromkeys(head(t) or t for t in a["titles"]))[:3]
