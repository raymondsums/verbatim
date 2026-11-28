"""Mock interview with follow-ups, and Coaching. Run: python3 -m pytest tests

No model is called: every model call is a stub, runs and the coach memory
go to a temp dir, and the deck and Story Bank lookups are stubbed.
"""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402,F401  keep tests off the real notes and .env

import interviewer as iv  # noqa: E402
import practice  # noqa: E402

JOB = {"company": "Acme", "role": "Product Designer", "date": "2026-10-10",
       "status": "Interviewing", "link": ""}
DECK = ["Why Acme?", "How do you work with engineers?"]
BACKGROUND = "Led the checkout redesign at Bluebird. Completion went from 48% to 71%."
BANK = "## Checkout redesign\nSituation: Half left checkout.\nResult: 48% to 71%."
DASH = chr(0x2014)


@pytest.fixture()
def tmp(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(practice, "PRACTICE_DIR", d)
    monkeypatch.setattr(practice, "deck_questions", lambda jid: list(DECK))
    monkeypatch.setattr(practice, "story_bank", lambda: BANK)
    monkeypatch.setattr(iv, "role_note", lambda job: "")
    return d


class Model:
    """Stands in for llm.run: hands back the given replies in order."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, system, schema, prompt, timeout=120, model="sonnet"):
        self.calls.append({"system": system, "schema": schema, "prompt": prompt})
        return dict(self.replies.pop(0))


# ── The interviewer

def test_parse_tags():
    assert iv.parse("[T3.1] Tell me about a project.")[:3] == ("question", 3, 1)
    assert iv.parse("[T3.2] Who else?")[:3] == ("follow", 3, 2)
    kind, _, _, notes = iv.parse("[N] One. [N] Two. [N] Three.")
    assert kind == "notes" and notes == ["One.", "Two.", "Three."]
    assert iv.parse("[T1.1] Hi " + DASH + " there")[3] == "Hi, there"


def test_prompt_uses_deck_and_story_bank_and_no_app_name(tmp):
    p = iv.build_prompt(JOB, "We want a designer. Verbatim is great.")
    assert "Why Acme?" in p and "Checkout redesign" in p
    assert "verbatim" not in p.lower()
    assert "the hiring manager for Product Designer at Acme" in p


def test_rounds_change_who_asks(tmp):
    practice.set_round("acme-2026-10-10", "recruiter")
    assert practice.round_for(JOB) == "recruiter"
    assert "recruiter at Acme" in iv.build_prompt(JOB)
    with pytest.raises(practice.PracticeError):
        practice.set_round("acme-2026-10-10", "nope")


def test_run_start_turns_finish(tmp):
    m = Model({"reply": "[T1.1] Hi, tell me about yourself."},
              {"reply": "[T1.2] Got it. What was your part?"},
              {"reply": "[N] Best was the opener. [N] Weakest was why Acme. [N] Not ready for your part."})
    s = iv.start(JOB, "posting", m)
    assert s["turns"][0]["text"] == "Hi, tell me about yourself."
    reply = iv.turn(s, "I lead design at Bluebird, um, mostly checkout.", 12000, False, "posting", run=m)
    assert reply["kind"] == "follow" and reply["topic"] == 1
    assert "The call so far" in m.calls[1]["prompt"]
    assert "Hi, tell me about yourself." in m.calls[1]["prompt"]
    done = iv.finish(practice.load(s["job"], s["id"]), "posting", m)
    assert done["turns"][-1]["kind"] == "notes" and len(done["turns"][-1]["notes"]) == 3
    n = done["numbers"]
    assert n["answers"] == 1 and n["fillers"] == 1 and n["followups"] == [["About you", 1]]
    assert practice.sessions(s["job"])[0]["has_feedback"]


def test_model_error_is_a_practice_error(tmp):
    import llm

    def broken(*a, **k):
        raise llm.LLMError("no key")
    with pytest.raises(practice.PracticeError):
        iv.start(JOB, "", broken)


def test_delete_undo_final(tmp):
    s = iv.start(JOB, "", Model({"reply": "[T1.1] Hi."}))
    practice.remove(s["job"], s["id"], "delete")
    assert practice.sessions(s["job"]) == []
    practice.remove(s["job"], s["id"], "undo")
    assert len(practice.sessions(s["job"])) == 1
    practice.remove(s["job"], s["id"], "delete")
    practice.remove(s["job"], s["id"], "final")
    with pytest.raises(practice.PracticeError):
        practice.remove(s["job"], s["id"], "undo")


# ── Coaching

def notes(**kw):
    base = {"worked": "Clear start.", "cut": "Drop the team history.", "lead": "Lead with the 71% number.",
            "tip": "Say your part first.", "opener": "I led checkout at Bluebird and completion went to 71%.",
            "story": "Checkout redesign", "again": "", "better": "",
            "memory": ["Buries the number at the end."]}
    base.update(kw)
    return base


def test_coach_notes_saved_on_the_run_not_the_transcript(tmp):
    s = iv.start(JOB, "", Model({"reply": "[T1.1] Walk me through a project."}))
    m = Model(notes())
    row = practice.coach_answer(s, "I worked on checkout.", 9000, False, BACKGROUND, BANK, "posting", m)
    assert row["try"] == 1 and row["notes"]["story"] == "Checkout redesign"
    assert m.calls[0]["schema"] is practice.COACH_SCHEMA
    saved = practice.load(s["job"], s["id"])
    assert saved["tries"][0]["text"] == "I worked on checkout."
    assert len(saved["turns"]) == 1
    # memory lines are said to you
    assert practice.coach_memory()["lines"] == ["You bury the number at the end."]


def test_coach_drops_invented_numbers_and_unknown_stories(tmp):
    s = iv.start(JOB, "", Model({"reply": "[T1.1] Walk me through a project."}))
    row = practice.coach_answer(s, "I worked on checkout.", 0, True, BACKGROUND, BANK, "",
                                Model(notes(opener="It went up 300%.", story="Made up story")))
    assert row["notes"]["opener"] == "" and row["notes"]["story"] == ""


def test_coach_second_try_sees_the_first(tmp):
    s = iv.start(JOB, "", Model({"reply": "[T1.1] Walk me through a project."}))
    practice.coach_answer(s, "First try.", 0, True, BACKGROUND, BANK, "", Model(notes()))
    m = Model(notes(better="You led with your part this time."))
    row = practice.coach_answer(practice.load(s["job"], s["id"]), "Second try.", 0, True,
                                BACKGROUND, BANK, "", m)
    assert row["try"] == 2 and "THEIR LAST TRY AT THIS QUESTION\nFirst try." in m.calls[0]["prompt"]


def test_second_person():
    assert practice._second_person("They bury the number.") == "You bury the number."
    assert practice._second_person("Leads with their part now.") == "You lead with your part now."
