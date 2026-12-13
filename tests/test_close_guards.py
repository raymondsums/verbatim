"""A job closes only when its own board answered cleanly and no longer lists
it. A failed fetch, an empty answer, or a run that would close too many at
once closes nothing (2026-12-12: one run on 12-01 closed 211 still-listed
jobs). No network and no model: boards and feeds are stubs."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401  keep tests off the real vault and .env

from jobs import boards, watch  # noqa: E402
from test_watch import store  # noqa: E402


def _post(pid, title="Product Designer", location="San Francisco"):
    return {"pid": pid, "title": title, "url": "https://x.test/" + pid, "location": location,
            "remote": False, "posted": "", "updated": "", "text": "A posting. " * 30}


def _setup(monkeypatch, feeds_by_slug):
    def fetch(slug):
        f = feeds_by_slug[slug]
        if isinstance(f, Exception):
            raise f
        return list(f)
    monkeypatch.setitem(watch.FETCH, "ashby", fetch)
    monkeypatch.setattr(boards, "all_boards", lambda: [
        {"ats": "ashby", "slug": s, "name": s, "employer": s, "verified": True} for s in feeds_by_slug])
    monkeypatch.setattr(watch, "config", lambda: {"cities": ["San Francisco"], "allow_us_remote": True})
    import tempfile
    monkeypatch.setattr(watch, "COOLDOWN_PATH", os.path.join(tempfile.mkdtemp(), "cooldown.json"))


def _run():
    watch._run(notify=False, score=False, log=lambda *a: None)


def _closed():
    con = watch.db()
    try:
        return {r[0] for r in con.execute("SELECT id FROM jobs WHERE closed IS NOT NULL")}
    finally:
        con.close()


def test_failed_or_empty_fetch_closes_nothing(monkeypatch):
    feeds = {"acme": [_post("1"), _post("2")]}
    _setup(monkeypatch, feeds)
    with store():
        _run()
        feeds["acme"] = RuntimeError("503 from the board")
        _run()
        assert _closed() == set()
        feeds["acme"] = []
        _run()
        assert _closed() == set()
        feeds["acme"] = [_post("1")]           # answers cleanly, 2 is gone: only 2 closes
        _run()
        assert _closed() == {"ashby:acme:2"}


def test_still_listed_stays_open_even_off_the_filters(monkeypatch):
    feeds = {"acme": [_post("1")]}
    _setup(monkeypatch, feeds)
    with store():
        _run()
        feeds["acme"] = [_post("1", location="New York City")]   # moved out of his places
        _run()
        assert _closed() == set()


def test_too_many_gone_from_one_board_closes_none(monkeypatch):
    many = [_post(str(i)) for i in range(watch.CLOSE_MAX_BOARD + 1)]
    feeds = {"acme": many + [_post("keep")]}
    _setup(monkeypatch, feeds)
    with store():
        _run()
        feeds["acme"] = [_post("keep")]
        _run()
        assert _closed() == set()


def test_a_run_closing_a_big_share_closes_none(monkeypatch):
    # 30 boards of 2 jobs; one job gone from each: 30 of 60 is over the share.
    feeds = {"b%d" % i: [_post("a"), _post("b")] for i in range(30)}
    _setup(monkeypatch, feeds)
    with store():
        _run()
        for k in feeds:
            feeds[k] = [_post("a")]
        _run()
        assert _closed() == set()
        for k in feeds:                         # a normal run: one board, a few gone
            feeds[k] = [_post("a"), _post("b")]
        feeds["b0"] = [_post("x")]
        _run()
        assert _closed() == {"ashby:b0:a", "ashby:b0:b"}


def test_a_429_or_404_closes_nothing(monkeypatch):
    import requests
    feeds = {"acme": [_post("1")]}
    _setup(monkeypatch, feeds)
    with store():
        _run()
        for code in (429, 404):
            r = requests.Response()
            r.status_code = code
            feeds["acme"] = requests.HTTPError("%d Client Error" % code, response=r)
            _run()
            assert _closed() == set(), code


def test_workday_429_backs_off_and_retries(monkeypatch):
    from jobs import common

    class R:
        def __init__(self, code):
            self.status_code, self.headers = code, {"Retry-After": "0"}
        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)
        def json(self):
            return {"total": 0, "jobPostings": []}
    answers = [R(429), R(429), R(200)]

    class S:
        def post(self, *a, **k):
            return answers.pop(0)
    monkeypatch.setattr(watch, "session", lambda: S())
    monkeypatch.setattr(common, "WORKDAY_GAP", 0.01)
    monkeypatch.setattr(common, "WORKDAY_GAP_MAX", 0.04)
    monkeypatch.setattr(common, "_wd_next", {})
    monkeypatch.setattr(common, "_wd_gap", {})
    assert watch._fetch_workday("acme|wd9|careers", "design", 20) == []
    assert answers == [] and common._wd_gap["wd9"] > 0.01     # retried twice, cluster slowed
    answers[:] = [R(429)] * watch.WORKDAY_TRIES
    try:
        watch._fetch_workday("acme|wd9|careers", "design", 20)
    except RuntimeError:
        pass                                                 # still 429 after the tries: a failed read
    else:
        raise AssertionError("a lasting 429 was read as an empty board")


def test_a_workday_job_missing_from_one_read_stays_open(monkeypatch):
    feeds = {"acme|wd5|careers": [_post("1"), _post("2")]}

    def fetch(slug):
        return list(feeds[slug])
    monkeypatch.setitem(watch.FETCH, "workday", fetch)
    monkeypatch.setattr(boards, "all_boards", lambda: [
        {"ats": "workday", "slug": "acme|wd5|careers", "name": "Acme", "employer": "acme", "verified": True}])
    monkeypatch.setattr(watch, "config", lambda: {"cities": ["San Francisco"], "allow_us_remote": True})
    import tempfile
    monkeypatch.setattr(watch, "COOLDOWN_PATH", os.path.join(tempfile.mkdtemp(), "cooldown.json"))
    with store():
        _run()
        feeds["acme|wd5|careers"] = [_post("1")]     # the search left 2 out this time
        _run()
        assert _closed() == set()
