"""First run: a resume in, a reviewed profile and master content out.

1. text_of(): the text of a PDF or DOCX. A PDF with almost no text is a
   scan (a picture of a page), and that is said plainly instead of guessed.
2. parse(): one model call reads the resume into sections. Every fact
   comes back with the resume line it came from, and each value is checked
   against the resume text: a fact the resume does not contain word for
   word is marked "check this" rather than trusted.
3. The setup page shows one section at a time. Nothing is saved until the
   person confirms a section.
4. save_section(): merges into profile.json. A field that already has a
   different value keeps it unless the person picked the new one on the
   page. Work history and education are added, never replaced.
5. master_md(): content/master.md in the shape tailoring reads. When one
   exists, only roles it does not mention yet are added, at the end.
"""

import io
import json
import os
import re
import tempfile
import threading
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_PATH = os.environ.get("VERBATIM_PROFILE") or os.path.join(BASE_DIR, "profile.json")
MASTER_PATH = os.environ.get("VERBATIM_MASTER") or os.path.join(BASE_DIR, "content", "master.md")
DRAFT_PATH = os.path.join(BASE_DIR, "data", "resume_draft.json")
_lock = threading.Lock()


class OnboardError(Exception):
    pass


# ── Text out of a file

def text_of(name, data):
    """(text, kind). Raises OnboardError with a plain reason."""
    low = (name or "").lower()
    if low.endswith(".pdf") or data[:5] == b"%PDF-":
        return _pdf_text(data), "pdf"
    if low.endswith(".docx") or data[:2] == b"PK":
        return _docx_text(data), "docx"
    if low.endswith((".txt", ".md")):
        return data.decode("utf-8", "replace"), "text"
    raise OnboardError("Use a PDF or a Word file (.docx)")


def _pdf_text(data):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise OnboardError("PDF reading isn't installed. Run ./setup again.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise OnboardError("This PDF has a password. Save a copy without one and try again.")
        pages = [p.extract_text() or "" for p in reader.pages]
    except OnboardError:
        raise
    except Exception:
        raise OnboardError("This PDF couldn't be read. Try saving it again, or use a Word file.")
    text = "\n".join(pages)
    letters = len(re.findall(r"[A-Za-z]", text))
    if letters < 40 * max(1, len(pages)):
        raise OnboardError("This PDF looks like a scan, a picture of a page with no text in it. "
                           "Export your resume as a PDF from Word or Google Docs, or paste the text instead.")
    return _tidy(text)


def _docx_text(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        raise OnboardError("This Word file couldn't be read. Save it again as .docx, or use a PDF.")
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        p = re.sub(r"<w:tab/>", "\t", p)
        p = re.sub(r"<w:br/>", "\n", p)
        bits = re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, re.S)
        line = "".join(bits)
        if "<w:numPr>" in p and line:
            line = "- " + line
        paras.append(line)
    import html
    text = html.unescape("\n".join(paras))
    if len(re.findall(r"[A-Za-z]", text)) < 40:
        raise OnboardError("This Word file has almost no text in it")
    return _tidy(text)


def _tidy(text):
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


# ── Reading it with the model

SYSTEM = """You read one person's resume into sections for a job application
tool. You only copy and sort what the resume says. Never invent, never fill
gaps, never round numbers. For every fact, "source" is the exact line from
the resume it came from, copied character for character. When the resume
does not say something, leave the value empty.

Also suggest what job they are likely to look for next, from the most
recent roles. The person reviews these.
- titles: 2 to 4 short job titles as postings write them. The first is
  the plain name of the job with no unit, specialty or level (for example
  "Registered Nurse", not "Charge Nurse" or "Registered Nurse,
  Medical-Surgical"; "Backend Engineer", not "Payments Engineer").
- also_titles: up to 6 other short wordings postings use for the same job,
  including common abbreviations.
- summary: one line on who they are, from the resume only: their role,
  years and setting, like "Registered nurse with 6 years in acute care".
  No guesses about what they want, no names, no he or she.
- field: one or two words.
- tags: 8 to 12 kinds of employer or setting in their field, one or two
  lowercase words each, like "hospital", "clinic", "startup", "fintech"."""

_FACT = {"type": "object", "properties": {"value": {"type": "string"}, "source": {"type": "string"}},
         "required": ["value", "source"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "contact": {"type": "object", "properties": {
            k: _FACT for k in ("name", "email", "phone", "location", "linkedin", "portfolio", "github")},
            "required": ["name", "email", "phone", "location", "linkedin", "portfolio", "github"]},
        "summary": _FACT,
        "roles": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "company": {"type": "string"},
            "location": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
            "source": {"type": "string"},
            "bullets": {"type": "array", "items": {"type": "string"}}},
            "required": ["title", "company", "start", "end", "source", "bullets"]}},
        "education": {"type": "array", "items": {"type": "object", "properties": {
            "school": {"type": "string"}, "degree": {"type": "string"},
            "discipline": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
            "source": {"type": "string"}},
            "required": ["school", "degree", "end", "source"]}},
        "skills": {"type": "array", "items": {"type": "string"}},
        "certifications": {"type": "array", "items": {"type": "string"}},
        "projects": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "what": {"type": "string"}, "source": {"type": "string"}},
            "required": ["name", "what", "source"]}},
        "job": {"type": "object", "properties": {
            "titles": {"type": "array", "items": {"type": "string"}},
            "also_titles": {"type": "array", "items": {"type": "string"}},
            "level": {"type": "string", "enum": ["junior", "mid", "senior", "lead", "manager", "director"]},
            "years": {"type": "integer"},
            "field": {"type": "string"},
            "summary": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}}},
            "required": ["titles", "also_titles", "level", "years", "field", "summary", "tags"]},
    },
    "required": ["contact", "summary", "roles", "education", "skills", "projects", "job"],
}


def parse(text, cli=None):
    """The resume as sections with sources, each fact checked against the text."""
    if cli is None:
        from jobs.fit import cli
    res = cli("THE RESUME\n\n" + text[:30000], SYSTEM, SCHEMA)
    return check_sources(res, text)


def _norm(s):
    return re.sub(r"[^a-z0-9@.+]+", " ", (s or "").lower()).strip()


def _found(value, text_n):
    v = _norm(value)
    return bool(v) and v in text_n


def check_sources(res, text):
    """Mark each fact: found (its value is in the resume) or check."""
    tn = _norm(text)
    for k, f in (res.get("contact") or {}).items():
        if isinstance(f, dict):
            f["found"] = _found(f.get("value"), tn)
    s = res.get("summary") or {}
    if isinstance(s, dict):
        s["found"] = _found(s.get("value"), tn)
    for r in res.get("roles") or []:
        r["found"] = _found(r.get("company"), tn) and _found(r.get("title"), tn)
        r["bullets"] = [b for b in r.get("bullets") or [] if b.strip()]
    for e in res.get("education") or []:
        e["found"] = _found(e.get("school"), tn)
    for p in res.get("projects") or []:
        p["found"] = _found(p.get("name"), tn)
    return res


def save_draft(res, text):
    with _lock:
        os.makedirs(os.path.dirname(DRAFT_PATH), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(DRAFT_PATH), suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump({"parsed": res, "text": text}, f, indent=1)
        os.replace(tmp, DRAFT_PATH)


def load_draft():
    try:
        with open(DRAFT_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ── Saving what was confirmed

CONTACT_KEYS = ("name", "email", "phone", "location", "linkedin", "portfolio", "github")


def load_profile():
    try:
        with open(PROFILE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_profile(p):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PROFILE_PATH), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PROFILE_PATH)


def conflicts(section, values, profile=None):
    """Fields where the saved profile already says something different."""
    profile = load_profile() if profile is None else profile
    out = {}
    if section == "contact":
        for k in CONTACT_KEYS:
            new, old = (values.get(k) or "").strip(), str(profile.get(k) or "").strip()
            if new and old and new != old:
                out[k] = old
    return out


def _key(*parts):
    return "|".join(_norm(p) for p in parts)


def save_section(section, values, keep=None):
    """Merge one confirmed section into profile.json. keep: fields where the
    person chose the value already saved. Returns what changed."""
    keep = set(keep or [])
    with _lock:
        p = load_profile()
        changed = []
        if section == "contact":
            for k in CONTACT_KEYS:
                v = (values.get(k) or "").strip()
                if not v or k in keep:
                    continue
                if str(p.get(k) or "").strip() != v:
                    p[k] = v
                    changed.append(k)
            if values.get("years_of_experience"):
                if "years_of_experience" not in keep and not p.get("years_of_experience"):
                    p["years_of_experience"] = str(values["years_of_experience"])
                    changed.append("years_of_experience")
        elif section == "roles":
            have = {_key(r.get("company"), r.get("title"), r.get("start")) for r in p.get("employment_history") or []}
            for r in values.get("roles") or []:
                row = {k: (r.get(k) or "").strip() for k in ("company", "title", "location", "start", "end")}
                if not row["company"] or _key(row["company"], row["title"], row["start"]) in have:
                    continue
                p.setdefault("employment_history", []).append(row)
                changed.append(row["company"])
        elif section == "education":
            have = {_key(e.get("school"), e.get("degree")) for e in p.get("education") or []}
            for e in values.get("education") or []:
                row = {k: (e.get(k) or "").strip() for k in ("school", "degree", "discipline", "start", "end")}
                if not row["school"] or _key(row["school"], row["degree"]) in have:
                    continue
                p.setdefault("education", []).append(row)
                changed.append(row["school"])
        else:
            raise OnboardError("Unknown section")
        # Facts that are never guessed start empty, so forms flag them.
        for k in ("authorized_to_work_in_us", "requires_sponsorship", "work_authorization", "sponsorship"):
            p.setdefault(k, None)
        p.setdefault("eeo", {"gender": None, "race_ethnicity": None, "veteran_status": None,
                             "disability_status": None})
        _write_profile(p)
        return changed


# ── Master content

def master_md(parsed):
    """content/master.md in the shape tailoring reads (see content/master.example.md)."""
    lines = ["# Master content", "",
             "Everything tailoring writes from. It reorders and rewords what is here and never "
             "invents, so add detail: numbers, projects, what changed because of your work.", ""]
    summ = (parsed.get("summary") or {}).get("value") if isinstance(parsed.get("summary"), dict) else parsed.get("summary")
    lines += ["## Summary", "", summ or "One paragraph on who you are and the work you want.", ""]
    lines += ["## Experience", ""]
    for r in parsed.get("roles") or []:
        lines += _role_md(r)
    if parsed.get("projects"):
        lines += ["## Projects", ""]
        for p in parsed["projects"]:
            lines += ["#### %s" % p.get("name", "").strip(), "", (p.get("what") or "").strip(), ""]
    lines += ["## Education", ""]
    for e in parsed.get("education") or []:
        bits = [e.get("school"), e.get("degree"), e.get("discipline")]
        lines.append("- " + ", ".join(b.strip() for b in bits if b and b.strip()) +
                     (" (%s)" % e["end"].strip() if (e.get("end") or "").strip() else ""))
    lines.append("")
    if parsed.get("certifications"):
        lines += ["## Certifications", ""] + ["- %s" % c for c in parsed["certifications"]] + [""]
    lines += ["## Skills", "", ", ".join(parsed.get("skills") or []), ""]
    return "\n".join(lines)


def _role_md(r):
    dates = " - ".join(x.strip() for x in (r.get("start"), r.get("end")) if (x or "").strip())
    head = "### %s, %s" % ((r.get("title") or "").strip(), (r.get("company") or "").strip())
    if (r.get("location") or "").strip():
        head += ", %s" % r["location"].strip()
    if dates:
        head += " (%s)" % dates
    return [head, ""] + ["- %s" % b.strip().lstrip("-• ").strip() for b in r.get("bullets") or []] + [""]


def _example_master():
    try:
        with open(os.path.join(BASE_DIR, "content", "master.example.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def merge_master(parsed, current=None):
    """(new text, added role names). An existing file is kept as is, and only
    roles it does not mention are added at the end."""
    if current is None:
        try:
            with open(MASTER_PATH, encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = ""
    if not current.strip() or current.strip() == _example_master().strip():
        return master_md(parsed), [r.get("company") for r in parsed.get("roles") or []]
    low = current.lower()
    new = [r for r in parsed.get("roles") or [] if (r.get("company") or "").strip().lower() not in low]
    if not new:
        return current, []
    add = ["", "## Added from your resume", ""]
    for r in new:
        add += _role_md(r)
    return current.rstrip() + "\n" + "\n".join(add), [r.get("company") for r in new]


def save_master(text):
    os.makedirs(os.path.dirname(MASTER_PATH), exist_ok=True)
    if os.path.exists(MASTER_PATH):
        with open(MASTER_PATH, encoding="utf-8") as f:
            old = f.read()
        if old != text:
            with open(MASTER_PATH + ".pre-setup", "w", encoding="utf-8") as f:
                f.write(old)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(MASTER_PATH), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, MASTER_PATH)


def has_master():
    try:
        with open(MASTER_PATH, encoding="utf-8") as f:
            text = f.read().strip()
        return len(text) > 200 and text != _example_master().strip()
    except OSError:
        return False
