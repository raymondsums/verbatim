"""The easy install: model providers, the user's own job answers, resume
reading, job sources, the setup routes and the scripts.

Nothing here calls a real model or a real job board: the providers are
fake servers on localhost and the model is a stub. The people are made up.
"""

import _isolate  # noqa: F401

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import claude_check
import llm
import onboard
from jobs import common, fit, search, sources

HERE = os.path.dirname(os.path.abspath(__file__))
RESUMES = os.path.join(HERE, "fixtures", "resumes")
ROOT = os.path.dirname(HERE)

NURSE = {"titles": ["Registered Nurse", "Charge Nurse"], "also_titles": ["RN"],
         "level": "mid", "years": 6, "summary": "Registered nurse with 6 years in acute care",
         "field": "nursing", "where": "both", "cities": ["Sacramento, CA"],
         "deal_breakers": ["nights only"], "dream_companies": ["Sutterfield Health"],
         "tags": ["hospital", "clinic", "home health"]}
BACKEND = {"titles": ["Backend Engineer", "Software Engineer"], "also_titles": ["Backend Developer"],
           "level": "mid", "years": 5, "summary": "Backend engineer with 5 years in Go and Python",
           "field": "software", "where": "remote", "cities": [],
           "tags": ["fintech", "startup", "developer tools"]}


@pytest.fixture
def answers(tmp_path, monkeypatch):
    """Save answers the way the setup page does, into temp files only."""
    monkeypatch.setenv("VERBATIM_JOB_SEARCH", str(tmp_path / "job_search.json"))
    monkeypatch.setattr(common, "CONFIG_PATH", str(tmp_path / "config.json"))

    def use(a):
        search.save(a)
        return search.load()
    return use


# ── Provider layer

class _Fake(BaseHTTPRequestHandler):
    replies = []          # list of (status, body dict), served in order
    seen = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        _Fake.seen.append({"path": self.path, "body": body, "headers": dict(self.headers)})
        status, out = _Fake.replies.pop(0) if _Fake.replies else (500, {})
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake(tmp_path, monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Fake.replies, _Fake.seen = [], []
    monkeypatch.setenv("VERBATIM_LLM", str(tmp_path / "llm.json"))
    monkeypatch.setenv("VERBATIM_ENV", str(tmp_path / ".env"))
    for k in ("ANTHROPIC_API_KEY", "LLM_API_KEY", "VERBATIM_ANTHROPIC_KEY", "VERBATIM_OPENAI_KEY"):
        monkeypatch.delenv(k, raising=False)
    yield "http://127.0.0.1:%d" % srv.server_port
    srv.shutdown()


def _chat(text):
    return 200, {"choices": [{"message": {"content": text}}]}


SCHEMA = {"type": "object", "properties": {"tier": {"type": "string", "enum": ["strong", "look"]},
                                           "n": {"type": "integer"}}, "required": ["tier", "n"]}


def test_claude_code_is_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("VERBATIM_LLM", str(tmp_path / "none.json"))
    monkeypatch.setenv("LLM_PROVIDER", "")
    calls = []
    monkeypatch.setattr(llm, "_run_claude_cli", lambda *a: calls.append(a) or {"tier": "look", "n": 1})
    assert llm.run("SYS", SCHEMA, "hi", timeout=5) == {"tier": "look", "n": 1}
    assert calls and llm.is_default() and llm.summary()["label"] == "Claude Code"


def test_the_older_env_settings_still_work(fake, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("LLM_BASE_URL", fake + "/v1")
    monkeypatch.setenv("LLM_MODEL", "m0")
    _Fake.replies = [_chat('{"tier": "strong", "n": 3}')]
    assert llm.run("SYS", SCHEMA, "p", timeout=5) == {"tier": "strong", "n": 3}
    assert _Fake.seen[0]["body"]["model"] == "m0"
    # A choice saved on the setup page wins over .env.
    llm.save_choice("openai", model="m1", base_url=fake + "/v1", preset="ollama")
    _Fake.replies = [_chat('{"tier": "look", "n": 1}')]
    llm.run("SYS", SCHEMA, "p", timeout=5)
    assert _Fake.seen[1]["body"]["model"] == "m1"


def test_openai_compatible_sends_the_system_prompt_and_schema(fake, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "")
    llm.save_choice("openai", model="m1", base_url=fake + "/v1", preset="ollama")
    _Fake.replies = [_chat('{"tier": "strong", "n": 3}')]
    assert llm.run("SYS", SCHEMA, "the prompt", timeout=5) == {"tier": "strong", "n": 3}
    sent = _Fake.seen[0]["body"]
    assert sent["model"] == "m1" and sent["messages"][0] == {"role": "system", "content": "SYS"}
    assert sent["response_format"]["type"] == "json_schema"


def test_bad_json_is_asked_again_then_accepted(fake):
    llm.save_choice("openai", model="m1", base_url=fake + "/v1", preset="ollama")
    _Fake.replies = [_chat("Sure! here you go"), _chat('{"tier": "maybe", "n": 1}'),
                     _chat('```json\n{"tier": "look", "n": 2}\n```')]
    assert llm.run("SYS", SCHEMA, "p", timeout=5) == {"tier": "look", "n": 2}
    assert len(_Fake.seen) == 3
    assert "not valid" in _Fake.seen[1]["body"]["messages"][-1]["content"]


def test_a_wrong_answer_three_times_is_an_error(fake):
    llm.save_choice("openai", model="m1", base_url=fake + "/v1", preset="ollama")
    _Fake.replies = [_chat("no"), _chat("still no"), _chat('{"tier": "x", "n": 1}')]
    with pytest.raises(llm.LLMError, match="did not fit"):
        llm.run("SYS", SCHEMA, "p", timeout=5)


def test_a_server_without_response_format_is_asked_plainly(fake):
    llm.save_choice("openai", model="m1", base_url=fake + "/v1", preset="lmstudio")
    _Fake.replies = [(400, {"error": {"message": "response_format not supported"}}),
                     _chat('{"tier": "strong", "n": 1}')]
    assert llm.run("SYS", SCHEMA, "p", timeout=5) == {"tier": "strong", "n": 1}
    assert "response_format" not in _Fake.seen[1]["body"]


def test_failures_say_what_happened(fake):
    llm.save_choice("openai", model="nope", base_url=fake + "/v1", preset="custom", key="sk-test-123456789")
    _Fake.replies = [(401, {"error": {"message": "bad key"}})]
    assert "key was turned down" in llm.test_connection()["says"]
    _Fake.replies = [(404, {"error": "model not found"})]
    assert "model name" in llm.test_connection()["says"]
    llm.save_choice("openai", model="llama3.1", base_url="http://127.0.0.1:9/v1", preset="ollama")
    assert "Is it running" in llm.test_connection()["says"]
    llm.save_choice("openai", model="gpt-5-mini", preset="openai", key="")
    assert "Add your OpenAI key" in llm.test_connection()["says"]


def test_anthropic_uses_a_forced_tool_and_its_own_key_name(fake, monkeypatch):
    monkeypatch.setitem(llm.PROVIDERS["anthropic"], "base_url", fake + "/v1")
    llm.save_choice("anthropic", model="claude-x", key="sk-ant-abcdefgh1234")
    _Fake.replies = [(200, {"content": [{"type": "tool_use", "name": "answer", "input": {"tier": "look", "n": 7}}]})]
    assert llm.run("SYS", SCHEMA, "p", timeout=5) == {"tier": "look", "n": 7}
    sent = _Fake.seen[0]
    assert sent["body"]["tool_choice"] == {"type": "tool", "name": "answer"}
    assert sent["body"]["model"] == "claude-x"
    assert sent["headers"].get("x-api-key") == "sk-ant-abcdefgh1234"
    env = open(os.environ["VERBATIM_ENV"]).read()
    assert "VERBATIM_ANTHROPIC_KEY=" in env and "ANTHROPIC_API_KEY=" not in env.replace("VERBATIM_ANTHROPIC_KEY", "")
    assert "ANTHROPIC_API_KEY" not in os.environ
    assert llm.summary()["key"] == "****1234"
    assert "sk-ant" not in json.dumps(llm.summary()) and "sk-ant" not in json.dumps(llm.describe())


def test_saving_a_key_keeps_the_other_lines(fake):
    with open(os.environ["VERBATIM_ENV"], "w") as f:
        f.write("OBSIDIAN_API_KEY=abc\nPORT=5070\n")
    llm.set_key("VERBATIM_OPENAI_KEY", "k1")
    llm.set_key("VERBATIM_OPENAI_KEY", "k2")
    lines = open(os.environ["VERBATIM_ENV"]).read().splitlines()
    assert lines == ["OBSIDIAN_API_KEY=abc", "PORT=5070", "VERBATIM_OPENAI_KEY=k2"]
    with pytest.raises(ValueError):
        llm.set_key("ANTHROPIC_API_KEY", "x")


def test_ollama_if_it_is_running(tmp_path, monkeypatch):
    """One real call to a local Ollama, when one is installed and running."""
    import requests
    try:
        tags = requests.get("http://localhost:11434/api/tags", timeout=1).json().get("models") or []
    except Exception:
        pytest.skip("Ollama is not running here")
    if not tags:
        pytest.skip("Ollama has no model pulled")
    monkeypatch.setenv("VERBATIM_LLM", str(tmp_path / "llm.json"))
    llm.save_choice("openai", model=tags[0]["name"], preset="ollama")
    res = llm.test_connection()
    if "longer than" in res["says"]:
        pytest.skip("the local model is busy or still loading: " + res["says"])
    assert res["ok"], res["says"]


# ── Which billing Claude Code uses

@pytest.mark.parametrize("info,env,says", [
    ({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}, {}, "Your Claude Max plan"),
    # A setup-token or CLAUDE_CODE_OAUTH_TOKEN is the subscription too, not API billing.
    ({"loggedIn": True, "authMethod": "oauth_token", "subscriptionType": None}, {}, "Your Claude subscription"),
    ({"loggedIn": True, "authMethod": "oauth_token"}, {"CLAUDE_CODE_OAUTH_TOKEN": "x"}, "Your Claude subscription"),
    ({"loggedIn": True, "authMethod": "api_key"}, {}, "API billing (an API key in Claude Code's settings)"),
    ({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}, {"ANTHROPIC_API_KEY": "k"},
     "An ANTHROPIC_API_KEY in your environment, not your plan"),
    ({}, {}, ""),
])
def test_billing_names_the_subscription_and_only_keys_as_api(info, env, says):
    assert claude_check.billing(info, env) == says


# ── Your answers drive the job board

def test_titles_come_from_the_answers(answers):
    a = answers(NURSE)
    assert search.title_ok("Registered Nurse - Med/Surg Telemetry", a)
    assert search.title_ok("RN, Emergency Department, Nights", a)
    assert search.title_ok("Charge Nurse (Days)", a)
    assert not search.title_ok("Nurse Practitioner", a)
    assert not search.title_ok("Senior Product Designer", a)
    b = answers(BACKEND)
    assert search.title_ok("Senior Software Engineer, Backend", b)
    assert search.title_ok("Back-End Engineer II", b)
    assert search.title_ok("Backend Developer (Go)", b)
    assert not search.title_ok("Software Engineering Intern", b)
    assert not search.title_ok("Frontend Engineer", b)


def test_the_watcher_title_test_follows_the_answers(answers):
    answers(NURSE)
    assert common.is_wanted_title("Nurse, Registered (Days)")
    assert not common.is_wanted_title("Senior Product Designer")
    answers(dict(BACKEND, avoid_titles=["manager"]))
    assert not common.is_wanted_title("Software Engineer Manager")
    assert common.is_wanted_title("Software Engineers, Payments")


def test_no_answers_keeps_config_json_in_charge(tmp_path, monkeypatch):
    monkeypatch.setenv("VERBATIM_JOB_SEARCH", str(tmp_path / "missing.json"))
    assert search.title_ok("Registered Nurse") is None
    cfg = {"roles": ["data analyst"], "exclude": []}
    assert common.is_wanted_title("Senior Data Analyst", cfg)
    assert not common.is_wanted_title("Registered Nurse", cfg)


def test_saving_writes_the_watcher_config(answers, tmp_path):
    answers(NURSE)
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert "Registered Nurse" in cfg["roles"] and "RN" in cfg["roles"]
    assert cfg["cities"] == ["Sacramento"] and cfg["allow_remote"] and cfg["seniority"] == "mid"
    assert "intern" in cfg["exclude"] and not cfg["include_contract"]
    # A new config turns the job lists on, minus the ones that don't fit the field.
    assert cfg["careers_sites"] and cfg["himalayas_jobs"] and cfg["wwr_category"] == "all"
    assert not cfg["dribbble_jobs"] and not cfg["yc_jobs"] and not cfg["hn_jobs"]
    # Keys set by hand stay; the answers' keys follow the answers.
    cfg["notify_mac"] = False
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    answers(BACKEND)
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["notify_mac"] is False and cfg["cities"] == [] and cfg["allow_remote"]
    assert "Backend Engineer" in cfg["roles"]


def test_places_come_from_the_answers(answers):
    from jobs import watch
    answers(NURSE)
    cfg = watch.config()
    assert watch.location_ok("Sacramento, CA", False, cfg)
    assert not watch.location_ok("Denver, CO", False, cfg)
    answers(dict(NURSE, where="cities"))
    cfg = watch.config()
    assert not watch.location_ok("Remote, US", True, cfg)
    answers(BACKEND)
    cfg = watch.config()
    assert watch.location_ok("Remote - United States", True, cfg)


@pytest.mark.parametrize("who", [NURSE, BACKEND])
def test_the_fit_prompt_describes_them_not_anyone_else(answers, monkeypatch, tmp_path, who):
    monkeypatch.setattr(fit, "MASTER_PATH", str(tmp_path / "none.md"))
    monkeypatch.setattr(fit, "PROFILE_PATH", str(tmp_path / "none.json"))
    answers(who)
    text = fit.system() + fit.background()
    for word in ("product designer", " he ", " his ", " him "):
        assert word.lower() not in text.lower(), word
    assert who["titles"][0] in text and who["summary"].lower() in text.lower()
    for t in who["tags"]:
        assert '"%s"' % t in text


def test_must_haves_deal_breakers_and_sponsorship_only_when_given(answers):
    answers(BACKEND)
    assert "What they asked for" not in fit.system() and "sponsor" not in fit.system()
    answers(dict(NURSE, sponsorship=True, must_haves=["day shifts"]))
    s = fit.system()
    assert "nights only" in s and "need visa sponsorship" in s and "day shifts" in s


def test_nothing_to_score_against_means_nothing_is_scored(tmp_path, monkeypatch):
    from jobs import watch
    monkeypatch.setenv("VERBATIM_JOB_SEARCH", str(tmp_path / "missing.json"))
    monkeypatch.setattr(fit, "MASTER_PATH", str(tmp_path / "none.md"))
    assert not fit.has_background()
    assert watch.score_pending(None, log=lambda *_: None) == 0
    (tmp_path / "none.md").write_text(open(os.path.join(ROOT, "content", "master.example.md")).read())
    assert not fit.has_background()          # the example file is not yours
    (tmp_path / "none.md").write_text("# Master content\n\nMy own work.")
    assert fit.has_background()


def test_scoring_sends_their_background_and_reads_tiers(answers, monkeypatch):
    answers(NURSE)
    monkeypatch.setattr(fit, "background", lambda: "Registered nurse, med-surg, 6 years")
    seen = {}

    def cli(prompt, system, schema, model=None):
        seen.update(prompt=prompt, system=system)
        return {"jobs": [{"id": "a", "tier": "strong", "score": 91, "reason": "Med-surg RN role, close to your 6 years on a med-surg unit",
                          "gaps": [], "about": "Hospital", "tags": ["hospital"]},
                         {"id": "b", "tier": "stretch", "score": 40, "reason": "Asks for an NP license you don't list",
                          "gaps": ["NP license"], "about": "Clinic", "tags": ["clinic"]}]}
    monkeypatch.setattr(fit, "cli", cli)
    got = fit.score_batch([{"id": "a", "title": "Registered Nurse", "company": "X", "location": "Sacramento", "text": ""},
                           {"id": "b", "title": "Nurse Practitioner", "company": "Y", "location": "Sacramento", "text": ""}])
    assert got["a"]["tier"] == "strong" and got["b"]["tier"] == "stretch"
    assert "Registered nurse, med-surg" in seen["prompt"] and "nights only" in seen["system"]


def test_dream_companies_rank_a_step_up(answers):
    answers(NURSE)
    assert "more Sutterfield Health" in fit.all_prefs()
    tier, note = fit.adjust({"tier": "look", "company": "Sutterfield Health", "title": "RN"}, prefs=fit.all_prefs())
    assert tier == "strong" and "sutterfield health" in note.lower()


# ── Resume in, profile out

def test_resume_text_from_pdf_and_docx_and_a_scan_is_caught():
    t, kind = onboard.text_of("nurse.pdf", open(os.path.join(RESUMES, "nurse.pdf"), "rb").read())
    assert kind == "pdf" and "Dana Whitfield" in t and "Sutterfield" in t
    t, kind = onboard.text_of("backend.docx", open(os.path.join(RESUMES, "backend.docx"), "rb").read())
    assert kind == "docx" and "Larkspur Payments" in t and "- Built the payouts" in t
    with pytest.raises(onboard.OnboardError, match="scan"):
        onboard.text_of("scanned.pdf", open(os.path.join(RESUMES, "scanned.pdf"), "rb").read())
    with pytest.raises(onboard.OnboardError, match="PDF or a Word"):
        onboard.text_of("photo.png", b"\x89PNG....")


def _parsed():
    return {"contact": {"name": {"value": "Theo Ochoa", "source": "Theo Ochoa"},
                        "email": {"value": "theo.ochoa.dev@example.com", "source": ""},
                        "phone": {"value": "512-555-0199", "source": ""}},
            "summary": {"value": "Backend engineer.", "source": ""},
            "roles": [{"title": "Software Engineer II, Backend", "company": "Larkspur Payments", "start": "Jan 2023",
                       "end": "Present", "source": "", "bullets": ["Built the payouts service in Go."]},
                      {"title": "Software Engineer", "company": "Tumbleweed Analytics", "start": "Jun 2020",
                       "end": "Dec 2022", "source": "", "bullets": ["Wrote Python ETL jobs."]}],
            "education": [{"school": "University of Texas at Austin", "degree": "B.S. Computer Science", "end": "2020", "source": ""}],
            "skills": ["Go", "Python"], "projects": [], "job": {}}


def test_each_fact_is_checked_against_the_resume():
    text, _ = onboard.text_of("backend.docx", open(os.path.join(RESUMES, "backend.docx"), "rb").read())
    res = onboard.check_sources(_parsed(), text)
    assert res["contact"]["email"]["found"]
    assert not res["contact"]["phone"]["found"]          # 0199 is not on the resume
    assert all(r["found"] for r in res["roles"])


def test_saving_merges_and_never_overwrites_silently(tmp_path, monkeypatch):
    monkeypatch.setattr(onboard, "PROFILE_PATH", str(tmp_path / "profile.json"))
    (tmp_path / "profile.json").write_text(json.dumps({"email": "old@example.com", "employment_history": [
        {"company": "Larkspur Payments", "title": "Software Engineer II, Backend", "start": "Jan 2023"}]}))
    vals = {"name": "Theo Ochoa", "email": "new@example.com", "phone": "512"}
    assert onboard.conflicts("contact", vals) == {"email": "old@example.com"}
    onboard.save_section("contact", vals, keep=["email"])
    p = json.loads((tmp_path / "profile.json").read_text())
    assert p["email"] == "old@example.com" and p["name"] == "Theo Ochoa"
    assert p["requires_sponsorship"] is None and p["eeo"]["gender"] is None
    onboard.save_section("roles", {"roles": _parsed()["roles"]})
    p = json.loads((tmp_path / "profile.json").read_text())
    assert [r["company"] for r in p["employment_history"]] == ["Larkspur Payments", "Tumbleweed Analytics"]


def test_master_content_is_built_and_only_added_to(tmp_path, monkeypatch):
    monkeypatch.setattr(onboard, "MASTER_PATH", str(tmp_path / "content" / "master.md"))
    md, added = onboard.merge_master(_parsed(), current="")
    assert md.index("## Summary") < md.index("## Experience") < md.index("## Education") < md.index("## Skills")
    assert "### Software Engineer II, Backend, Larkspur Payments (Jan 2023 - Present)" in md
    assert "- Built the payouts service in Go." in md and added == ["Larkspur Payments", "Tumbleweed Analytics"]
    # The shipped example counts as empty.
    example = open(os.path.join(ROOT, "content", "master.example.md")).read()
    assert onboard.merge_master(_parsed(), current=example)[0] == md
    mine = "# Master content\n\n## Summary\n\nMine, by hand. " + "x" * 2000 + "\n\n### Engineer, Larkspur Payments\n"
    md2, added2 = onboard.merge_master(_parsed(), current=mine)
    assert md2.startswith(mine.rstrip()) and added2 == ["Tumbleweed Analytics"]
    onboard.save_master(md2)
    onboard.save_master(md)
    assert os.path.exists(onboard.MASTER_PATH + ".pre-setup")


# ── Job sources

def test_boards_are_read_from_links():
    assert sources.board_in("https://job-boards.greenhouse.io/acme/jobs/123") == ("greenhouse", "acme")
    assert sources.board_in("https://jobs.lever.co/acme") == ("lever", "acme")
    assert sources.board_in("https://jobs.ashbyhq.com/acme/abc-123") == ("ashby", "acme")
    assert sources.board_in("https://acme.wd1.myworkdayjobs.com/en-US/Careers") == ("workday", "acme|wd1|Careers")


def test_a_careers_page_that_embeds_a_board(monkeypatch):
    class R:
        text = '<script src="https://boards.greenhouse.io/embed/job_board?for=acmehealth"></script>'
    monkeypatch.setattr(sources.requests, "get", lambda *a, **k: R())
    assert sources.board_in("https://acmehealth.example/careers") == ("greenhouse", "acmehealth")


def test_companies_and_sites_are_added_once(tmp_path, monkeypatch):
    from jobs import boards as B
    monkeypatch.setattr(B, "BOARDS_EXTRA_PATH", str(tmp_path / "boards_extra.json"))
    monkeypatch.setattr(sources, "SITES_PATH", str(tmp_path / "sources.json"))
    assert sources.add_company("https://jobs.lever.co/acme")["ok"]
    assert sources.add_company("https://jobs.lever.co/acme")["says"] == "Already on your list"
    assert [c["slug"] for c in sources.companies()] == ["acme"]

    class Feed:
        status_code, text = 200, "<rss><item><title>Acme: Nurse</title><link>https://x/1</link></item></rss>"
    monkeypatch.setattr(sources.requests, "get", lambda *a, **k: Feed())
    assert sources.add_site("https://jobs.example/rss")["ok"]
    assert sources.feed_boards()[0]["ats"] == "rss"

    class Page:
        status_code, text = 200, "<html>not a feed</html>"
    monkeypatch.setattr(sources.requests, "get", lambda *a, **k: Page())
    assert not sources.add_site("https://jobs.example/page")["ok"]


def test_an_rss_feed_reads_as_postings(monkeypatch):
    from jobs import feeds

    class R:
        text = ("<rss><item><title>Registered Nurse at Valley Clinic</title><link>https://x.example/j/1</link>"
                "<pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate><description><![CDATA[<p>Days, 3x12</p>]]></description></item>"
                "<item><title>Acme Health: Charge Nurse</title><link>https://x.example/j/2</link></item></rss>")

        def raise_for_status(self):
            pass
    monkeypatch.setattr(feeds.requests, "get", lambda *a, **k: R())
    got = feeds.fetch_rss("https://x.example/feed")
    assert [(g["company"], g["title"]) for g in got] == [("Valley Clinic", "Registered Nurse"), ("Acme Health", "Charge Nurse")]
    assert "Days, 3x12" in got[0]["text"]
    assert feeds._wwr_url("all").endswith("/remote-jobs.rss")


def test_a_new_install_starts_from_the_shipped_boards(tmp_path, monkeypatch):
    from jobs import boards as B
    monkeypatch.setattr(B, "BOARDS_PATH", str(tmp_path / "boards.json"))
    starter = B.starter()
    assert len(starter) > 100 and all(b["ats"] in ("greenhouse", "lever", "ashby") for b in starter)
    keys = {(b["ats"], b["slug"]) for b in B.all_boards()}
    assert {(b["ats"], b["slug"]) for b in starter} <= keys
    # Names and board addresses only, all from the public seed list.
    seed = json.load(open(os.path.join(ROOT, "jobs", "seed_companies.json")))
    known = {(b["ats"], b["slug"].lower()) for b in seed["boards"]}
    shipped = json.load(open(os.path.join(ROOT, "jobs", "starter_boards.json")))["boards"]
    assert all(set(b) == {"name", "ats", "slug"} for b in shipped)
    assert all((b["ats"], b["slug"].lower()) in known for b in shipped)


# ── The scripts

def test_the_scripts_parse_and_uninstall_asks_first(tmp_path):
    for name in ("setup", "update", "uninstall"):
        assert subprocess.run(["bash", "-n", os.path.join(ROOT, name)]).returncode == 0
    # A copy of uninstall in a throwaway folder: answering no removes nothing.
    d = tmp_path / "verbatim"
    d.mkdir()
    (d / "uninstall").write_text(open(os.path.join(ROOT, "uninstall")).read())
    (d / "profile.json").write_text("{}")
    (d / "notes").mkdir()
    (d / "notes" / "a.md").write_text("mine")
    out = subprocess.run(["bash", str(d / "uninstall")], input="n\n", capture_output=True, text=True,
                         env=dict(os.environ, VERBATIM_LABEL="com.verbatim.pytest"))
    assert "Nothing removed" in out.stdout and (d / "profile.json").exists()
    # Yes to removing, no to deleting data: the data is copied out first.
    home = tmp_path / "home"
    home.mkdir()
    out = subprocess.run(["bash", str(d / "uninstall")], input="y\nn\n", capture_output=True, text=True,
                         env=dict(os.environ, HOME=str(home), VERBATIM_LABEL="com.verbatim.pytest"))
    assert not d.exists()
    kept = [p for p in home.iterdir() if p.name.startswith("Verbatim data")]
    assert kept and (kept[0] / "profile.json").exists() and (kept[0] / "notes" / "a.md").exists()


def test_setup_refuses_windows_and_keeps_the_claude_rules():
    src = open(os.path.join(ROOT, "setup")).read()
    assert "Windows isn't supported yet" in src
    assert "--bare" not in src and "export ANTHROPIC_API_KEY" not in src
    assert '"--bare"' not in open(os.path.join(ROOT, "llm.py")).read()


# ── The setup routes

def test_a_fresh_install_opens_on_setup(tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "PROFILE_PATH", str(tmp_path / "profile.json"))
    monkeypatch.setenv("VERBATIM_JOB_SEARCH", str(tmp_path / "missing.json"))
    c = server.app.test_client()
    r = c.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/setup")
    (tmp_path / "profile.json").write_text("{}")
    assert c.get("/").status_code == 200


def test_tailoring_and_filling_say_they_need_a_resume(tmp_path, monkeypatch):
    import autofill
    import server
    import tailor
    monkeypatch.setattr(tailor, "MASTER_PATH", str(tmp_path / "master.md"))
    monkeypatch.setattr(autofill, "PROFILE_PATH", str(tmp_path / "profile.json"))
    monkeypatch.setattr(onboard, "PROFILE_PATH", str(tmp_path / "profile.json"))
    monkeypatch.setattr(onboard, "MASTER_PATH", str(tmp_path / "master.md"))
    c = server.app.test_client()
    r = c.post("/api/tailor/start", json={})
    assert r.status_code == 409 and r.get_json()["needs_profile"]
    assert "/setup/resume" in r.get_json()["error"]
    assert c.post("/api/autofill/plan", json={}).status_code == 409
    assert c.get("/api/setup/state").get_json()["has_profile"] is False


def test_every_setup_step_has_its_own_address():
    import server
    c = server.app.test_client()
    for step in ("", "/check", "/model", "/resume", "/review/2", "/job", "/sources", "/matches"):
        r = c.get("/setup" + step)
        assert r.status_code == 200 and b"<title>Verbatim setup</title>" in r.data
    r = c.get("/extension-help")
    assert r.status_code == 200 and b"Add the extension" in r.data
    assert c.get("/setup/shots/3-loaded.png").status_code == 200


def test_the_model_routes_never_send_the_key_back(fake):
    import server
    c = server.app.test_client()
    r = c.post("/api/setup/llm", json={"provider": "openai", "preset": "openai", "key": "sk-secret-98765432"})
    assert r.status_code == 200 and r.get_json()["current"]["key"] == "****5432"
    body = c.get("/api/setup/llm").get_data(as_text=True)
    assert "sk-secret" not in body
    # The masked value sent back unchanged keeps the saved key.
    c.post("/api/setup/llm", json={"provider": "openai", "preset": "openai", "key": "****5432"})
    assert llm.get_key("VERBATIM_OPENAI_KEY") == "sk-secret-98765432"


def test_the_extension_says_hello(monkeypatch):
    import server
    c = server.app.test_client()
    r = c.post("/api/extension/hello", json={"version": "0.6.40"})
    assert r.status_code == 200 and r.get_json()["ok"]
    assert r.get_json()["onDisk"] == json.load(open(os.path.join(ROOT, "extension", "manifest.json")))["version"]
