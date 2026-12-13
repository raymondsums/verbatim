"""Board health check, read-only by default (2026-12-12).

    python3 -m jobs.audit_closed            # report only, writes nothing
    python3 -m jobs.audit_closed --reopen   # also reopen closed jobs still listed

Reports: how many closed jobs on watched boards their own board still lists
(wrong closes), and the blind boards: no clean read in BLIND_DAYS days, by
error kind. Reads each board once; never closes anything.
"""

import json
import sys

from jobs import boards as boards_mod, watch

BLIND_DAYS = 2


def blind(con, days=BLIND_DAYS):
    rows = con.execute(
        "SELECT key, last_ok, last_error FROM boards WHERE COALESCE(last_error, '') <> '' "
        "AND (last_ok IS NULL OR last_ok < datetime('now', 'localtime', ?))", ("-%d days" % days,)).fetchall()
    kinds = {}
    for r in rows:
        e = r["last_error"] or ""
        k = "429" if "429" in e else "404" if "404" in e else "other"
        kinds[k] = kinds.get(k, 0) + 1
    return {"boards": con.execute("SELECT count(*) FROM boards").fetchone()[0], "blind": len(rows),
            "by_error": kinds, "keys": [r["key"] for r in rows]}


def wrong_closes(con):
    watched = {(b["ats"], b["slug"]) for b in boards_mod.all_boards() if b["ats"] in watch.FETCH}
    by_board = {}
    for r in con.execute("SELECT id, ats, slug, company, title, text, tier, score FROM jobs "
                         "WHERE closed IS NOT NULL"):
        if (r["ats"], r["slug"]) in watched:
            by_board.setdefault((r["ats"], r["slug"]), []).append(r)
    keys = list(by_board)
    def read(k):
        try:
            return watch.FETCH[k[0]](k[1])
        except Exception as e:
            return e
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=watch.WORKERS) as pool:
        got = list(pool.map(read, keys))
    listed, unread = [], 0
    for k, postings in zip(keys, got):
        if isinstance(postings, Exception) or not postings:
            unread += 1
            continue
        pids = {"%s:%s:%s" % (k[0], k[1], p["pid"]) for p in postings}
        listed += [r for r in by_board[k] if r["id"] in pids
                   and not watch.is_defense(r["company"], r["title"], r["text"])]
    return listed, len(keys), unread


def main(reopen=False):
    con = watch.db()
    try:
        listed, nboards, unread = wrong_closes(con)
        if reopen and listed:
            con.executemany("UPDATE jobs SET closed=NULL WHERE id=?", [(r["id"],) for r in listed])
            con.commit()
        out = {"wrong_closes": len(listed), "reopened": len(listed) if reopen else 0,
               "boards_checked": nboards, "boards_unreadable": unread}
        b = blind(con)
        out.update({"boards": b["boards"], "blind_2d": b["blind"], "blind_by_error": b["by_error"]})
        print(json.dumps(out))
        for r in sorted(listed, key=lambda r: -(r["score"] or 0))[:40]:
            print("  %s | %s | %s %s" % (r["company"], r["title"], r["tier"], r["score"]))
    finally:
        con.close()


if __name__ == "__main__":
    main(reopen="--reopen" in sys.argv)
