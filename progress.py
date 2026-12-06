"""How long each step of a run really takes, so progress bars can be honest.

Every finished run adds one line to logs/progress_times.jsonl:
    {"kind": "both", "times": {"reading": 3.1, "writing": 27.4, "fitting": 35.0}, "at": ...}
A kind is a tailoring mode (both, resume, letter), page (the Tailor
page's own runs), or a one-step job
(pdf-letter, pdf-resume, revise-letter, revise-resume). A step's estimate
is the median of its last few real runs on this machine, so each machine
learns its own pace. Before there are runs, the defaults are times
measured on one machine on 2026-12-06.
"""

import json
import os
import statistics
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.environ.get("PROGRESS_TIMES") or os.path.join(BASE_DIR, "logs", "progress_times.jsonl")
KEEP = 8                 # runs per kind the estimate looks at
MIN_RUNS = 3             # below this many, the default fills in
MAX_LINES = 400          # the log is trimmed back to this

DEFAULTS = {
    "both": {"reading": 5, "writing": 28, "fitting": 10},     # from the job list
    "page": {"reading": 1, "writing": 28, "fitting": 30},     # the Tailor page
    "resume": {"reading": 5, "writing": 24, "fitting": 10},
    "letter": {"reading": 5, "writing": 20},
    "pdf-letter": {"making": 3},
    "pdf-resume": {"making": 4},
    "revise-letter": {"revising": 7},
    "revise-resume": {"revising": 9},
}

_LOCK = threading.Lock()
_CACHE = {"mtime": None, "rows": []}


def _rows():
    try:
        mtime = os.path.getmtime(LOG_PATH)
    except OSError:
        return []
    if mtime != _CACHE["mtime"]:
        rows = []
        try:
            with open(LOG_PATH, encoding="utf-8") as f:
                for line in f:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and isinstance(row.get("times"), dict):
                        rows.append(row)
        except OSError:
            return _CACHE["rows"]
        _CACHE.update(mtime=mtime, rows=rows)
    return _CACHE["rows"]


def record(kind, times):
    """One finished run's seconds per step."""
    times = {k: round(float(v), 1) for k, v in (times or {}).items() if v is not None and v >= 0}
    if not times:
        return
    line = json.dumps({"kind": kind, "times": times, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    with _LOCK:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        rows = _rows()
        if len(rows) >= MAX_LINES:
            keep = [json.dumps(r) for r in rows[-(MAX_LINES // 2):]]
            tmp = LOG_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("\n".join(keep + [line]) + "\n")
            os.replace(tmp, LOG_PATH)
        else:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")


def estimate(kind, step):
    """Typical seconds for this step: the median of its recent real runs."""
    seen = [r["times"][step] for r in _rows()
            if r.get("kind") == kind and isinstance(r["times"].get(step), (int, float))][-KEEP:]
    default = DEFAULTS.get(kind, {}).get(step, 10)
    # Until there are a few runs, the default counts as runs too, so one odd
    # run (a PDF that timed out) cannot set the pace on its own.
    seen += [default] * max(0, MIN_RUNS - len(seen))
    return max(1, round(statistics.median(seen)))


def estimates():
    """Every kind's steps with their estimates, for the page and the extension."""
    return {kind: {step: estimate(kind, step) for step in steps} for kind, steps in DEFAULTS.items()}


class Clock:
    """Times the steps of one run. step(key) closes the step before it."""

    def __init__(self):
        self.times, self.key, self.at = {}, None, time.time()

    def step(self, key):
        now = time.time()
        if self.key:
            self.times[self.key] = self.times.get(self.key, 0) + now - self.at
        self.key, self.at = key, now

    def finish(self, kind):
        self.step(None)
        record(kind, self.times)
