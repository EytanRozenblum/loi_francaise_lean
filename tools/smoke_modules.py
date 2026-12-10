#!/usr/bin/env python3
"""Print the Lean modules for a smoke build: FrLaw.Basic, the index, and the check modules that
hold the reference theorems of a few key texts (Lake builds the data modules they import, with
their well-formedness theorems).

  lake build $(python3 -I tools/smoke_modules.py [CIDs...])

Default: the Constitution, the Code civil, the Code pénal and the loi Informatique et libertés
(`SMOKE` in tools/generate.py). The generator gives these four check modules of their own, so the
smoke build needs the data of what they cite, about a third of the library, and not all of it.
Any other text works too, but its check module is shared with many others and imports most of
the data.
"""
import csv, gzip, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from generate import SMOKE          # the generator puts these texts in check modules of their own

ids = sys.argv[1:] or SMOKE
mods, seen = set(), set()
with gzip.open(os.path.join(ROOT, "results", "theorems.csv.gz"), "rt", newline="") as f:
    for row in csv.DictReader(f):
        if row["host"] in ids:
            mods.add(row["module"])
            seen.add(row["host"])
if set(ids) - seen:
    sys.exit(f"no check module holds theorems for {sorted(set(ids) - seen)}")
print("\n".join(["FrLaw.Basic", "FrLaw.Index"] + [f"FrLaw.C.{m}" for m in sorted(mods)]))
