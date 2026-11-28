"""Countries in config.json: places, searches and known boards. No network."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs import bigco  # noqa: E402
from jobs import boards  # noqa: E402
from jobs import common  # noqa: E402
from jobs import feeds  # noqa: E402
from jobs import watch  # noqa: E402

SG = {"countries": ["Singapore"], "allow_remote": True}
BOTH = {"countries": ["United States", "Singapore"], "cities": ["San Francisco"],
        "allow_remote": True}


def test_country_list_reads_the_list_the_single_key_and_neither():
    assert common.country_list({"countries": ["Singapore", "USA"]}) == ["Singapore", "United States"]
    assert common.country_list({"country": "Singapore"}) == ["Singapore"]
    assert common.country_list({"countries": "Singapore"}) == ["Singapore"]
    assert common.country_list({}) == []
    assert [c["name"] for c in common.search_countries({})] == ["United States"]
    assert [c["name"] for c in common.search_countries({"remote_country": "Germany"})] == ["Germany"]


def test_singapore_adds_its_city_to_your_own():
    assert common.all_cities(SG) == ["Singapore"]
    assert common.all_cities(BOTH) == ["San Francisco", "Singapore"]
    assert common.all_cities({"cities": ["Austin"]}) == ["Austin"]


def test_singapore_places_count():
    for place in ("Singapore", "SG", "Singapore, Singapore", "Remote - Singapore",
                  "One North, SG", "SGP"):
        assert watch.location_ok(place, False, SG), place
    for place in ("Remote, APAC", "Remote - Asia Pacific", "Remote, Southeast Asia", "Remote"):
        assert watch.location_ok(place, True, SG), place


def test_us_wording_does_not_pass_a_singapore_search():
    for place in ("Remote - US", "Remote, United States", "San Francisco, CA", "New York",
                  "Anywhere in the US", "Remote, North America"):
        assert not watch.location_ok(place, True, SG), place
    assert not watch.location_ok("Remote", True, SG, "Product Designer (Remote, US)")
    assert not watch.location_ok("APAC", False, SG)  # a region counts only for remote jobs
    assert not watch.location_ok("Remote, APAC", True, dict(SG, allow_remote=False))
    assert watch.location_ok("Remote, worldwide", True, SG)


def test_a_us_search_still_skips_singapore():
    us = {"cities": ["Austin"], "allow_remote": True}
    for cfg in (us, dict(us, countries=["United States"])):
        assert not watch.location_ok("Singapore", False, cfg)
        assert not watch.location_ok("Remote - Singapore", True, cfg)
        assert not watch.location_ok("Remote, APAC", True, cfg)
        assert watch.location_ok("Remote - US", True, cfg)
        assert watch.location_ok("Remote", True, cfg)


def test_two_countries_take_either():
    assert watch.location_ok("Singapore", False, BOTH)
    assert watch.location_ok("San Francisco, CA", False, BOTH)
    assert watch.location_ok("Remote - US", True, BOTH)
    assert watch.location_ok("Remote, APAC", True, BOTH)
    assert not watch.location_ok("London", False, BOTH)
    assert not watch.location_ok("Remote, Germany", True, BOTH)


def test_a_country_not_in_the_table_matches_its_name():
    cfg = {"countries": ["Germany"], "allow_remote": True}
    assert watch.location_ok("Remote, Germany", True, cfg)
    assert not watch.location_ok("Remote, United States", True, cfg)
    assert not watch.location_ok("Berlin", False, cfg)


def test_searches_follow_the_countries():
    assert feeds._himalayas_codes({}) == ["US"]
    assert feeds._himalayas_codes({"remote_country": "Germany"}) == [None]
    assert feeds._himalayas_codes(SG) == ["SG"]
    assert feeds._himalayas_codes(BOTH) == ["US", "SG"]
    assert feeds._himalayas_codes({"countries": ["Singapore", "Germany"]}) == [None]
    q = feeds.serp_queries(dict(BOTH, roles=["product designer"]))
    assert ("product designer", "San Francisco") in q
    assert ("product designer", "Singapore") in q
    assert ("product designer remote", "United States") in q
    assert ("product designer remote", "Singapore") in q
    assert feeds.serp_queries({"roles": ["nurse"], "cities": ["Denver"]}) == (
        ("nurse", "Denver"), ("nurse remote", "United States"))


def test_himalayas_names_your_country_first_from_a_long_list():
    j = {"locationRestrictions": ["Afghanistan", "Albania", "Andorra", "Armenia", "Singapore"]}
    assert feeds._himalayas_place(j, SG) == "Remote, Singapore"
    assert feeds._himalayas_place({"locationRestrictions": ["United States", "Canada"]}, {}) \
        == "Remote, United States"


def test_careers_sites_search_each_country(monkeypatch):
    monkeypatch.setattr(common, "load_config", lambda: BOTH)
    assert bigco.places("amazon") == ["USA", "SGP"]
    assert bigco.places("apple") == ["postLocation-USA", "postLocation-SGP"]
    assert bigco._codes() == {"US", "SG"}
    monkeypatch.setattr(common, "load_config", lambda: {})
    assert bigco.places("google") == ["United States"]


def test_singapore_boards_load_only_when_singapore_is_on(monkeypatch):
    monkeypatch.setattr(boards, "load_config", lambda: {})
    assert boards.country_boards() == []
    monkeypatch.setattr(boards, "load_config", lambda: SG)
    got = boards.country_boards()
    assert got and all(b["verified"] and b["source"] == "Singapore list" for b in got)
    first = (got[0]["ats"], got[0]["slug"])
    assert first not in {(b["ats"], b["slug"]) for b in boards.country_boards({first})}


def test_singapore_seed_list_is_well_formed():
    path = os.path.join(common.JOBS_DIR, "seed_companies.sg.json")
    with open(path) as f:
        rows = json.load(f)["boards"]
    assert len(rows) >= 20
    for b in rows:
        assert b["name"] and b["slug"], b
        assert b["ats"] in watch.FETCH, b
    assert len({(b["ats"], b["slug"]) for b in rows}) == len(rows)
