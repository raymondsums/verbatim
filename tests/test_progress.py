"""Progress times: each step's estimate is the median of its recent real runs."""

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRESS_TIMES", str(tmp_path / "times.jsonl"))
    import progress
    return importlib.reload(progress)


def test_defaults_before_any_run(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    assert p.estimate("both", "writing") == p.DEFAULTS["both"]["writing"]
    assert p.estimates()["pdf-resume"] == {"making": p.DEFAULTS["pdf-resume"]["making"]}


def test_one_odd_run_does_not_set_the_pace(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    p.record("both", {"writing": 300})
    assert p.estimate("both", "writing") == p.DEFAULTS["both"]["writing"]


def test_median_of_recent_runs(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    for secs in (20, 22, 40, 21):
        p.record("letter", {"reading": 4, "writing": secs})
    assert p.estimate("letter", "writing") == 22
    assert p.estimate("letter", "reading") == 4


def test_only_the_last_runs_count(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    for _ in range(10):
        p.record("pdf-letter", {"making": 50})
    for _ in range(p.KEEP):
        p.record("pdf-letter", {"making": 3})
    assert p.estimate("pdf-letter", "making") == 3


def test_clock_times_each_step(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    now = [100.0]
    monkeypatch.setattr(p.time, "time", lambda: now[0])
    c = p.Clock()
    c.step("reading")
    now[0] += 2
    c.step("writing")
    now[0] += 25
    c.step("fitting")
    now[0] += 9
    c.finish("resume")
    row = p._rows()[-1]
    assert row["kind"] == "resume"
    assert row["times"] == {"reading": 2.0, "writing": 25.0, "fitting": 9.0}


def test_log_is_trimmed(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    monkeypatch.setattr(p, "MAX_LINES", 10)
    for n in range(25):
        p.record("both", {"writing": n})
    assert len(p._rows()) <= 10
    assert p._rows()[-1]["times"]["writing"] == 24


def test_status_gives_estimates_from_runs(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    import server
    monkeypatch.setattr(server, "progress_mod", p)
    for secs in (30, 31, 32):
        p.record("letter", {"reading": 2, "writing": secs})
    job = server.LETTER_JOB
    saved = dict(job)
    try:
        job.clear()
        job.update({"status": "running", "started": 0, "mode": "letter"})
        server._stage(job, "writing")
        out = server.app.test_client().get("/api/tailor/status?mode=letter").get_json()
        assert out["stage"] == "writing"
        assert [(s["key"], s["est"]) for s in out["stages"]] == [("reading", 2), ("writing", 31)]
    finally:
        job.clear()
        job.update(saved)


def test_tailor_page_runs_learn_apart_from_job_list_runs(tmp_path, monkeypatch):
    p = _fresh(tmp_path, monkeypatch)
    import server
    monkeypatch.setattr(server, "progress_mod", p)
    for _ in range(3):
        p.record("page", {"reading": 0, "writing": 20, "fitting": 10})
    saved = dict(server.PAGE_JOB), dict(server.TAILOR_JOB)
    try:
        for job in (server.PAGE_JOB, server.TAILOR_JOB):
            job.clear()
            job.update({"status": "running", "started": 0, "mode": "both"})
            server._stage(job, "reading")
        c = server.app.test_client()
        page = {s["key"]: s["est"] for s in c.get("/api/tailor/status?mode=page").get_json()["stages"]}
        rows = {s["key"]: s["est"] for s in c.get("/api/tailor/status").get_json()["stages"]}
        assert page == {"reading": 1, "writing": 20, "fitting": 10}
        assert rows == p.DEFAULTS["both"]
    finally:
        for job, old in zip((server.PAGE_JOB, server.TAILOR_JOB), saved):
            job.clear()
            job.update(old)
