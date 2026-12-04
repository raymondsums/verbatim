"""The tailored resume, reviewed before the PDF: edit, revise from a note,
approve to remake the PDF. No model calls and no Chrome: both are stubs."""

import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401

import answers  # noqa: E402
import resume_template as rt  # noqa: E402
import resumes  # noqa: E402
import server  # noqa: E402
import tailor  # noqa: E402
from test_resume_template import PAGE  # noqa: E402

MASTER = "# Sam Example\n## Fernbrook Labs\nRoute Board: I redesigned the dispatch board.\n"
JD = "Northwind builds tools for field crews. You will design the dispatch app end to end."
BODY = "## Summary\n\nDesigner for field crews.\n\n## Experience\n\n### Designer · Fernbrook\n\n- Redesigned the dispatch board."


def _run_dir(out, template=False):
    d = os.path.join(out, "northwind-designer")
    os.makedirs(d)
    with open(os.path.join(d, "jd.txt"), "w") as f:
        f.write("Source: https://x.test/1\n\n" + JD)
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump({"company": "Northwind", "role": "Designer"}, f)
    body = rt.to_markdown(PAGE).strip() if template else BODY
    with open(os.path.join(d, "resume.md"), "w") as f:
        f.write("# Jordan\n\nj@x.test\n\n" + body + "\n")
    open(os.path.join(d, "resume.pdf"), "w").write("pdf")
    if template:
        open(os.path.join(d, "resume.html"), "w").write(PAGE)
    return d


@pytest.fixture()
def run(monkeypatch):
    out = tempfile.mkdtemp()
    monkeypatch.setattr(server, "OUTPUT_DIR", out)
    master = os.path.join(tempfile.mkdtemp(), "master.md")
    open(master, "w").write(MASTER)
    monkeypatch.setattr(tailor, "MASTER_PATH", master)
    monkeypatch.setattr(server, "load_profile", lambda: {"name": "Jordan"})
    made = []
    monkeypatch.setattr(server, "render_resume_pdf",
                        lambda md, profile, path: (made.append(md), open(path, "w").write("pdf")))
    return server.app.test_client(), out, made


def test_first_look_is_version_one_already_made(run):
    c, out, _ = run
    _run_dir(out)
    st = c.get("/api/resume/northwind-designer").get_json()
    assert st["approved"] == 1
    assert st["versions"][0]["text"] == BODY      # no name or contact block


def test_edit_revise_and_approve(run, monkeypatch):
    c, out, made = run
    d = _run_dir(out)
    seen = {}

    def cli(system, schema, prompt, timeout=None):
        seen["prompt"] = prompt
        return {"resume_md": "## Summary\n\nShort.\n\n## Experience\n\n### Designer · Fernbrook\n\n- Redesigned the dispatch board."}
    monkeypatch.setattr(answers, "_run_cli", cli)
    edited = BODY.replace("for field crews", "for field crews and dispatchers")
    st = c.post("/api/resume/northwind-designer/revise",
                json={"text": edited, "note": "shorten the summary"}).get_json()
    assert [v["source"] for v in st["versions"]] == ["draft", "edit", "note"]
    assert "dispatchers" in seen["prompt"] and "shorten the summary" in seen["prompt"]
    assert st["versions"][-1]["note"] == "shorten the summary"
    final = st["versions"][-1]["text"]
    st = c.post("/api/resume/northwind-designer/approve", json={"text": final}).get_json()
    assert st["approved"] == 3 and made[-1].strip() == final
    # Approving the revised text keeps its slot and its label.
    assert len(st["versions"]) == 3 and st["versions"][-1]["source"] == "note"
    md = open(os.path.join(d, "resume.md")).read()
    assert md.startswith("# Jordan") and "Short." in md
    assert "Short." in open(os.path.join(d, "resume.txt")).read()


def test_revise_needs_a_note(run):
    c, out, _ = run
    _run_dir(out)
    r = c.post("/api/resume/northwind-designer/revise", json={"text": BODY, "note": " "})
    assert r.status_code == 400


def test_bad_id_is_404(run):
    c, _, _ = run
    assert c.get("/api/resume/..%2Fx").status_code == 404
    assert c.post("/api/resume/nope/approve", json={"text": "x"}).status_code == 404


def test_template_edit_is_fitted_and_printed(run, monkeypatch):
    c, out, _ = run
    d = _run_dir(out, template=True)
    monkeypatch.setattr(rt, "load", lambda: PAGE)
    monkeypatch.setattr(server, "_chrome_print", lambda html, path: open(path, "w").write(html))
    monkeypatch.setattr(server, "_pdf_pages", lambda path: 1)
    text = c.get("/api/resume/northwind-designer").get_json()["versions"][0]["text"]
    edited = (text.replace("Raised use from 2% to 38%.", "Use went from 2% to 38%.")
                  .replace("Product Design, Prototyping, User Research",
                           "User Research, Product Design, Prototyping"))
    st = c.post("/api/resume/northwind-designer/approve", json={"text": edited}).get_json()
    assert st["notes"] == [] and st["approved"] == 2
    html = open(os.path.join(d, "resume.html")).read()
    assert "Use went from 2% to 38%." in html and "User&nbsp;Research, Product" in html


def test_template_refuses_layout_changes(run, monkeypatch):
    c, out, _ = run
    _run_dir(out, template=True)
    monkeypatch.setattr(rt, "load", lambda: PAGE)
    text = c.get("/api/resume/northwind-designer").get_json()["versions"][0]["text"]
    r = c.post("/api/resume/northwind-designer/approve", json={"text": text.replace("Tool.", "Tooling.")})
    assert r.status_code == 400 and "Tool." in r.get_json()["error"]
    r = c.post("/api/resume/northwind-designer/approve", json={"text": text.replace("07/26", "08/26")})
    assert r.status_code == 400 and "Put back" in r.get_json()["error"]


def test_template_too_long_edit_comes_back_as_a_note(run, monkeypatch):
    c, out, _ = run
    _run_dir(out, template=True)
    monkeypatch.setattr(rt, "load", lambda: PAGE)
    monkeypatch.setattr(server, "_chrome_print", lambda html, path: open(path, "w").write(html))
    monkeypatch.setattr(server, "_pdf_pages", lambda path: 1)
    text = c.get("/api/resume/northwind-designer").get_json()["versions"][0]["text"]
    long = text.replace("Raised use from 2% to 38%.", "Raised use " + "a lot " * 20 + ".")
    st = c.post("/api/resume/northwind-designer/approve", json={"text": long}).get_json()
    assert st["notes"] and "Kept the original Tool." in st["notes"][0]
    assert [v["source"] for v in st["versions"]] == ["draft", "edit", "fit"]
    assert "Raised use from 2% to 38%." in st["versions"][-1]["text"]


def test_template_revise_keeps_what_the_model_left_out(run, monkeypatch):
    c, out, _ = run
    _run_dir(out, template=True)
    monkeypatch.setattr(rt, "load", lambda: PAGE)
    text = c.get("/api/resume/northwind-designer").get_json()["versions"][0]["text"]
    mine = text.replace("Raised use from 2% to 38%.", "Use went from 2% to 38%.")
    monkeypatch.setattr(answers, "_run_cli", lambda s, sc, p, timeout=None: {
        "summary": "Designer with 8 years on car software.", "bullets": [], "order": [],
        "skills": [], "notes": []})
    st = c.post("/api/resume/northwind-designer/revise",
                json={"text": mine, "note": "shorter summary"}).get_json()
    last = st["versions"][-1]["text"]
    assert "Designer with 8 years on car software." in last
    assert "Use went from 2% to 38%." in last          # the user's edit survived
