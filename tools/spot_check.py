#!/usr/bin/env python3
"""Check a sample of the results against the database, without the generator's model.

  python3 -I tools/spot_check.py [--per-class 2000] [--seed 1]
  python3 -I tools/spot_check.py --self-test

The kernel proves the fault lists against the Lean data. It does not prove that the Lean data
says what LEGI says: that is the generator's work (tools/generate.py builds, for every text,
its nodes, its chains of versions and its indexes). This script takes rows of
results/all-tagged-refs.csv.gz and answers the same questions again with plain SQL on
.cache/legi.sqlite, one row at a time, sharing no code with the generator:

  ok / dead   the article the row resolved to exists in the cited text; some version in its
              chain is in force (ok) or none is (dead); when found by identifier, the tag's
              identifier is one of the chain's; when found by number, the tag's identifier is
              nowhere in the text and the article bears the tag's number
  dangling    the tag's identifier is nowhere in the cited text, and no article of it bears
              the number
  text not    no version of the cited text is in force
  in force

Only references to articles are sampled (sections are few). A disagreement is printed and makes
the script fail. `--self-test` turns 500 right rows into wrong ones (a live target called dead,
a dead one called live, an existing one called dangling) and requires that every one of them
is reported, and none of the untouched rows. Needs the database, so it is not run in CI.
"""
import argparse, collections, csv, gzip, json, os, random, sqlite3, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, ".cache", "legi.sqlite")
RES = os.path.join(ROOT, "results")
canon = lambda s: (s or "").replace("*", "")


class Checker:
    def __init__(self, date):
        self.date, self.db, self.cache = date, sqlite3.connect(DB), {}

    def live(self, etat, debut, fin):
        return etat in ("VIGUEUR", "ABROGE_DIFF") and debut <= self.date < fin

    def q(self, sql, *p):
        return self.db.execute(sql, p).fetchall()

    def text(self, cid):
        """-> (is a version in force?, article versions, every identifier the text knows)."""
        if cid not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            # the copy that is kept when a text sits on both sides: the one modified last
            sides = self.q("SELECT dossier, max(seq), max(modif) FROM textes WHERE cid=? GROUP BY dossier", cid)
            d = max(sides, key=lambda r: (r[1], r[2], r[0].endswith("non_vigueur")))[0] if sides else None
            arts, ids, in_force = {}, set(), False
            if d:
                in_force = any(self.live(*v) for v in self.q("SELECT etat, debut, fin FROM textes WHERE cid=? AND dossier=?", cid, d))
                arts = {r[0]: r[1:] for r in self.q(
                    "SELECT id, num, etat, debut, fin, versions FROM articles WHERE dossier=? AND cid=?", d, cid)}
                ids = set(arts)
                for v in arts.values():                 # the VERSIONS lists
                    ids.update(v[4].split())
                for i, c in self.q("SELECT id, chain FROM enfants WHERE dossier=? AND cid=?", d, cid):
                    ids.add(i)                          # the struct entries
                    ids.add(c)
            self.cache[cid] = (in_force, arts, ids)
        return self.cache[cid]

    @staticmethod
    def chain(arts, start):
        """Every version linked to `start` through the VERSIONS lists, in either direction."""
        seen, todo = set(), [start]
        while todo:
            x = todo.pop()
            if x in seen or x not in arts:
                continue
            seen.add(x)
            todo.extend(arts[x][4].split())
        grew = True
        while grew:
            grew = False
            for i, v in arts.items():
                if i not in seen and seen & set(v[4].split()):
                    seen.add(i)
                    grew = True
        return seen

    def check(self, r):
        """-> the reasons why the row disagrees with the database (none if it agrees)."""
        status, cid, tid, num = r["status"], r["target_cid"], r["target_id"], r["target_num"]
        in_force, arts, ids = self.text(cid)
        live = self.live
        if status == "text-not-in-force":
            return ["the cited text has a version in force"] if in_force else []
        if not in_force:
            return ["the cited text is not in force"]
        why = []
        if status == "dangling":
            if tid in ids:
                why.append("the identifier is in the text")
            for i, v in arts.items():
                # an article bears a number through its version in force, or else its latest one
                if canon(num) and canon(v[0]) == canon(num):
                    ch = self.chain(arts, i)
                    lv = [x for x in ch if live(*arts[x][1:4])]
                    rep = max(lv, key=lambda x: (arts[x][2], x)) if lv else max(ch, key=lambda x: (arts[x][2], arts[x][3], x))
                    if canon(arts[rep][0]) == canon(num):
                        why.append(f"article {rep} bears the number")
                        break
            return why
        rid = r["resolved_id"]
        if rid not in arts:
            return ["the resolved article is not in the cited text"]
        ch = self.chain(arts, rid)
        alive = any(live(*arts[x][1:4]) for x in ch)
        if alive != (status == "ok"):
            why.append(f"a version of the chain is {'in force' if alive else 'not in force'}")
        if r["stale_id"]:
            if tid in ids:
                why.append("marked stale, but the identifier is in the text")
            if canon(arts[rid][0]) != canon(num):
                why.append("found by number, but the article bears another number")
        else:
            known = set(ch)
            for x in ch:
                known.update(arts[x][4].split())
            if tid not in known:
                why.append("found by identifier, but the identifier is not one of the chain's")
        return why


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-class", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    date = json.load(open(os.path.join(RES, "counts.json")))["date"]
    ck, rnd = Checker(date), random.Random(a.seed)
    rows = [r for r in csv.DictReader(gzip.open(os.path.join(RES, "all-tagged-refs.csv.gz"), "rt", newline=""))
            if r["class"] in ("internal", "external") and r["target_id"][4:8] == "ARTI"]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["status"]].append(r)

    if a.self_test:
        ok = rnd.sample([r for r in by["ok"] if not r["stale_id"]], 500)
        dead = rnd.sample(by["dead"], 400)
        right = ok[:200] + dead[:200]
        wrong = ([dict(r, status="dead") for r in ok[200:400]] + [dict(r, status="ok") for r in dead[200:]]
                 + [dict(r, status="dangling") for r in ok[400:]])
        missed = sum(1 for r in wrong if not ck.check(r))
        false_alarms = sum(1 for r in right if ck.check(r))
        print(f"self-test: {len(wrong)} wrong rows, {len(wrong) - missed} reported; "
              f"{len(right)} right rows, {false_alarms} reported")
        sys.exit(1 if missed or false_alarms else 0)

    bad, done = [], collections.Counter()
    for status in ("ok", "dead", "dangling", "text-not-in-force"):
        pool = by[status]
        for r in (pool if len(pool) <= a.per_class else rnd.sample(pool, a.per_class)):
            done[status] += 1
            bad += [(why, r) for why in ck.check(r)]
    for why, r in bad[:40]:
        print(f"DISAGREE [{r['status']}] {why}: {r['host']} {r['site']} -> {r['label']} "
              f"({r['target_cid']} {r['target_id']} {r['target_num']})")
    print("checked again with SQL: " + ", ".join(f"{n:,} {s}" for s, n in done.items()) + f"; {len(bad)} disagreement(s)")
    json.dump({"date": date, "seed": a.seed, "sampled": dict(done), "disagreements": len(bad)},
              open(os.path.join(RES, "spot-check.json"), "w"), indent=2)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
