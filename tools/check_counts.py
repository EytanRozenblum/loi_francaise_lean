#!/usr/bin/env python3
"""Check that results/counts.json agrees with the CSVs and Lean files it summarises.

  python3 -I tools/check_counts.py

Recounts from results/{all-tagged-refs,dangling-refs,theorems}.csv.gz, results/dangling-refs.md
and FrLaw/{Num,D,C}/*.lean, and exits 1 on any mismatch. Needs no cache and no Lean, so CI runs
it on every push.
"""
import collections, csv, glob, gzip, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
LIB = os.path.join(ROOT, "FrLaw")
bad = []


def check(name, got, want):
    if got != want:
        bad.append(f"{name}: recounted {got}, counts.json says {want}")


def rows(name):
    with gzip.open(os.path.join(RES, name), "rt", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


c = json.load(open(os.path.join(RES, "counts.json")))
allr = rows("all-tagged-refs.csv.gz")
A = collections.Counter((r["class"], r["ctx"], r["status"]) for r in allr)
n = lambda cls=None, ctx=None, st=None: sum(v for (a, b, s), v in A.items()
                                             if (cls is None or a == cls) and (ctx is None or b == ctx) and (st is None or s == st))
check("tagged_references_total", len(allr), c["tagged_references_total"])

# theorems: one row per reference theorem; the fault lists the kernel proved add up to the same numbers
th = rows("theorems.csv.gz")
T = collections.Counter()
for r in th:
    for k in ("references", "dangling", "dead", "stale", "renumbered", "absent"):
        T[(r["context"], k)] += int(r[k])
        T[(r["context"], r["class"], k)] += int(r[k])

kernel = 0
for ctx, key in (("art", "in_articles"), ("modif", "in_amending_articles"), ("visas", "in_visas")):
    b = c[key]
    real = lambda st: n("internal", ctx, st) + n("external", ctx, st)
    stale = sum(1 for r in allr if r["ctx"] == ctx and r["stale_id"] and r["class"] in ("internal", "external"))
    found = sum(1 for r in allr if r["ctx"] == ctx and r["stale_id"] and r["status"] in ("ok", "dead"))
    renum = sum(1 for r in allr if r["ctx"] == ctx and r["renumbered"])
    checked = n("internal", ctx) + n("external", ctx) - n("internal", ctx, "whole-text") - n(None, ctx, "not-in-build")
    kernel += checked
    check(f"{key}.references", n(ctx=ctx), b["references"])
    check(f"{key}.checked_by_kernel", checked, b["checked_by_kernel"])
    check(f"{key}.resolve_in_force", real("ok"), b["resolve_in_force"])
    check(f"{key}.internal_dangling", n("internal", ctx, "dangling"), b["internal_dangling"])
    check(f"{key}.external_dangling", n("external", ctx, "dangling"), b["external_dangling"])
    check(f"{key}.dangling", real("dangling"), b["dangling"])
    check(f"{key}.internal_dead", n("internal", ctx, "dead"), b["internal_dead"])
    check(f"{key}.external_dead", n("external", ctx, "dead"), b["external_dead"])
    check(f"{key}.dead", real("dead"), b["dead"])
    check(f"{key}.text_not_in_force", n("external", ctx, "text-not-in-force"), b["text_not_in_force"])
    check(f"{key}.stale_id", stale, b["stale_id"])
    check(f"{key}.stale_id_found_by_number", found, b["stale_id_found_by_number"])
    check(f"{key}.renumbered", renum, b["renumbered"])
    check(f"{key}.untargeted", n("untargeted", ctx), b["untargeted"])
    check(f"{key}.other_collection", n("other-collection", ctx), b["other_collection"])
    check(f"{key}.no_text", n("no-text", ctx), b["no_text"])
    # the same numbers, from the fault lists in the theorem statements
    check(f"theorems {ctx}: references", T[(ctx, "references")], b["checked_by_kernel"])
    check(f"theorems {ctx}: dangling", T[(ctx, "dangling")], b["dangling"])
    check(f"theorems {ctx}: internal dangling", T[(ctx, "internal", "dangling")], b["internal_dangling"])
    check(f"theorems {ctx}: dead", T[(ctx, "dead")], b["dead"])
    check(f"theorems {ctx}: absent", T[(ctx, "absent")], b["text_not_in_force"])
    check(f"theorems {ctx}: stale", T[(ctx, "stale")], b["stale_id_found_by_number"])
    check(f"theorems {ctx}: renumbered", T[(ctx, "renumbered")], b["renumbered"])
check("checked_by_kernel", kernel, c["checked_by_kernel"])
check("dangling_refs_total", c["in_articles"]["dangling"], c["dangling_refs_total"])
check("dead_refs_total", c["in_articles"]["dead"], c["dead_refs_total"])

# the report holds exactly the failing rows of the full list
dang = rows("dangling-refs.csv.gz")
check("dangling-refs.csv.gz rows", len(dang), n(st="dangling") + n(st="dead") + n(st="text-not-in-force"))

# Lean sources: modules and theorems
L = c["lean"]
count = lambda sub: len(glob.glob(os.path.join(LIB, sub, "*.lean")))
ths = lambda sub, rx: sum(len(re.findall(rx, open(p, encoding="utf-8").read(), re.M))
                          for p in glob.glob(os.path.join(LIB, sub, "*.lean")))
check("lean.number_modules", count("Num"), L["number_modules"])
check("lean.data_modules", count("D"), L["data_modules"])
check("lean.check_modules", count("C"), L["check_modules"])
check("lean.reference_theorems (csv)", len(th), L["reference_theorems"])
check("lean.reference_theorems (FrLaw/C)", ths("C", r"^theorem "), L["reference_theorems"])
check("lean.encoding_theorems", ths("Num", r"^theorem "), L["encoding_theorems"])
check("lean.well_formed_theorems", ths("D", r"^theorem wf_"), L["well_formed_theorems"])
check("lean.well_formed_pieces", ths("D", r"^theorem t_\w+_ok "), L["well_formed_pieces"])
check("lean.theorems", L["reference_theorems"] + L["encoding_theorems"] + L["well_formed_theorems"]
      + L["well_formed_pieces"] + L["index_theorems"], L["theorems"])

# the headline of the human-readable report
md = open(os.path.join(RES, "dangling-refs.md"), encoding="utf-8").read()
m = re.search(r"Headline: ([\d,]+) dangling references in the articles in force\*\* \(([\d,]+) internal \+ ([\d,]+) external\)", md)
if not m:
    bad.append("dangling-refs.md: headline not found")
else:
    a = c["in_articles"]
    check("dangling-refs.md headline", [int(x.replace(",", "")) for x in m.groups()],
          [a["dangling"], a["internal_dangling"], a["external_dangling"]])

if bad:
    print("counts.json disagrees with the files it summarises:")
    print("\n".join("  " + b for b in bad))
    sys.exit(1)
print(f"ok: counts.json agrees with {len(allr):,} references, {len(th):,} reference theorems, "
      f"{count('D')} data modules, {count('C')} check modules and the dangling report")
