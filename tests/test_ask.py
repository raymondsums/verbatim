"""Ask: the chat panel's server side. Run: python3 -m pytest tests

No model is called: llm.run is a stub."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401  keep tests off the real notes and .env

import server  # noqa: E402

H = {"X-Verbatim-Ask": "1"}


@pytest.fixture()
def client(monkeypatch):
    server._ask_hits.clear()
    seen = {}

    def run(system, schema, prompt, timeout=120, model="sonnet"):
        seen["prompt"] = prompt
        return {"reply": "You have one interview " + chr(0x2014) + " Acme."}
    monkeypatch.setattr(server.llm, "run", run)
    monkeypatch.setattr(server.applied_mod, "list_jobs",
                        lambda: [{"company": "Acme", "role": "Designer", "status": "Interviewing", "date": "2026-10-10"}])
    c = server.app.test_client()
    c.seen = seen
    return c


def test_needs_the_header(client):
    assert client.post("/api/ask", json={"text": "hi"}).status_code == 403


def test_answers_with_page_and_applications(client):
    r = client.post("/api/ask", json={"text": "What is next?", "where": "Prep",
                                      "history": [{"r": "you", "x": "hello"}, {"r": "ask", "x": "hi"}]}, headers=H)
    d = r.get_json()
    assert d["ok"] and d["say"] == "You have one interview, Acme."
    p = client.seen["prompt"]
    assert "Acme | Designer | Interviewing" in p and "THE PAGE THEY ARE ON\nPrep" in p and "You: hello" in p


def test_rate_guard(client):
    for _ in range(40):
        client.post("/api/ask", json={"text": "x"}, headers=H)
    assert client.post("/api/ask", json={"text": "x"}, headers=H).status_code == 429
