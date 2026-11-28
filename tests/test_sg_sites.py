"""Singapore careers sites and role-neutral searches, from saved sample
responses. No network."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs import bigco  # noqa: E402
from jobs import common  # noqa: E402
from jobs import feeds  # noqa: E402
from jobs import watch  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sg")
SG = {"countries": ["Singapore"], "allow_remote": True,
      "roles": ["sales", "account executive", "business development"]}


def _fixture(name):
    with open(os.path.join(FIX, name)) as f:
        return json.load(f)


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


class _Text:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _grab(monkeypatch, cfg):
    monkeypatch.setattr(common, "load_config", lambda: cfg)
    with open(os.path.join(FIX, "grab_feed.xml")) as f:
        feed = f.read()
    calls = []

    class S:
        def get(self, url, timeout=None, **kw):
            calls.append(url)
            return _Text(feed)
    monkeypatch.setattr(bigco, "_session", lambda site, warm=None: S())
    return calls


def test_grab_feed_reads_singapore_jobs_into_the_job_shape(monkeypatch):
    calls = _grab(monkeypatch, SG)
    jobs = bigco.fetch_grab()
    assert calls == [bigco.GRAB_FEED]
    assert len(jobs) == 2  # the Malaysia job is left out
    j = jobs[0]
    assert set(j) == {"pid", "title", "url", "location", "remote", "posted", "updated",
                      "text", "emptype"}
    assert j["pid"] == "744000163419170"
    assert j["title"] == "Merchant Sales Executive, GrabMart & GrabPay"
    assert j["url"].startswith("https://www.grab.careers/en/jobs/744000163419170/")
    assert j["location"] == "Singapore" and j["remote"] is False
    assert j["posted"] == "2026-11-24T09:51:34"
    assert j["emptype"] == "Full-time"
    assert j["text"] and "<" not in j["text"]


def test_grab_titles_go_through_the_users_own_roles(monkeypatch):
    _grab(monkeypatch, SG)
    kept = [j["title"] for j in bigco.fetch_grab() if common.is_wanted_title(j["title"], SG)]
    assert kept == ["Merchant Sales Executive, GrabMart & GrabPay"]
    _grab(monkeypatch, {"countries": ["Malaysia"]})
    assert [j["location"] for j in bigco.fetch_grab()][0].endswith("Malaysia")


def test_uob_searches_each_role_in_singapore_only(monkeypatch):
    monkeypatch.setattr(common, "load_config", lambda: SG)
    monkeypatch.setattr(bigco.time, "sleep", lambda n: None)
    bodies = []

    def post(url, json=None, **kw):
        bodies.append(json)
        return _Resp(_fixture("uob_jobs.json"))
    monkeypatch.setattr(bigco.requests, "post", post)
    jobs = bigco.fetch_uob()
    assert [b["searchText"] for b in bodies] == SG["roles"]
    assert all(b["appliedFacets"] == {"locationCountry": ["80938777cac5440fab50d729f9634969"]}
               for b in bodies)
    assert len(jobs) == 3  # the same three on every search, kept once
    j = jobs[0]
    assert j["location"] == "Central Region (City Area), Singapore"
    assert j["url"] == ("https://uobgroup.wd3.myworkdayjobs.com/UOBExternal"
                        "/job/Central-Region-City-Area/PORTFOLIO-SALES-OFFICER_JR102067")
    assert j["posted"]
    cfg = dict(watch.DEFAULTS, **SG)
    assert watch.location_ok(j["location"], j["remote"], cfg, j["title"])
    monkeypatch.setattr(common, "load_config", lambda: {})
    bodies.clear()
    assert bigco.fetch_uob() == [] and bodies == []


def test_grab_and_uob_are_read_only_when_singapore_is_searched(monkeypatch):
    monkeypatch.setattr(common, "load_config", lambda: {})
    assert bigco.country_boards() == []
    monkeypatch.setattr(common, "load_config", lambda: SG)
    assert sorted(b["slug"] for b in bigco.country_boards()) == ["grab", "uob"]
    assert not {"grab", "uob"} & set(bigco.NAMES)  # not part of careers_sites


def test_singapore_list_keeps_off_smartrecruiters_and_has_ocbc():
    with open(os.path.join(common.JOBS_DIR, "seed_companies.sg.json")) as f:
        rows = json.load(f)["boards"]
    assert not [b for b in rows if b["ats"] == "smartrecruiters"]
    assert {"ats": "workday", "slug": "ocbc|wd102|External", "name": "OCBC"} in rows


def test_google_and_meta_search_your_roles_not_design(monkeypatch):
    monkeypatch.setattr(common, "load_config", lambda: SG)
    assert bigco.own_roles()
    assert bigco._google_searches() == [({"q": q}, 3) for q in SG["roles"]]
    monkeypatch.setattr(common, "load_config", lambda: {})
    assert not bigco.own_roles()
    assert bigco._google_searches() == [({"category": "USER_EXPERIENCE"}, 5)]


def test_smartrecruiters_asks_for_each_country_searched(monkeypatch):
    urls = []
    monkeypatch.setattr(watch, "_get", lambda url: urls.append(url) or {"content": [], "totalFound": 0})
    for cfg, want in (({}, ["country=us&"]), (SG, ["country=sg&"]),
                      ({"countries": ["United States", "Singapore"]}, ["country=us&", "country=sg&"]),
                      ({"countries": ["Germany"]}, ["?limit="])):
        urls.clear()
        monkeypatch.setattr(watch, "load_config", lambda c=cfg: c)
        watch.fetch_smartrecruiters("Grab")
        assert len(urls) == len(want) and all(w in u for w, u in zip(want, urls)), (cfg, urls)


def test_wwr_reads_the_category_you_name():
    assert feeds._wwr_url("design") == feeds.WWR_RSS
    assert feeds._wwr_url("") == feeds.WWR_RSS
    assert feeds._wwr_url("remote-sales-and-marketing-jobs") == \
        "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss"
    b = feeds.boards({"wwr_jobs": True, "wwr_category": "remote-sales-and-marketing-jobs"})
    assert b[0]["slug"] == "remote-sales-and-marketing-jobs"
    assert feeds.boards({"wwr_jobs": True})[0]["slug"] == "design"
