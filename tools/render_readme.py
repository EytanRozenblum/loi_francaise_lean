#!/usr/bin/env python3
"""Fill tools/README.template.md with numbers from results/ -> README.md.

  python3 -I tools/render_readme.py

A placeholder is `{{path.to.value}}`, looked up in results/counts.json, with three additions:
`build.*` (results/build.json), `snapshot.*` (results/snapshot.json) and `d.*` (values derived
here, such as percentages). Whole numbers are written with thousands separators. A placeholder
that cannot be filled stops the script: no number in the README is typed by hand.
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
c = json.load(open(os.path.join(RES, "counts.json")))
snap = json.load(open(os.path.join(RES, "snapshot.json")))
bp = os.path.join(RES, "build.json")
c["build"] = json.load(open(bp)) if os.path.exists(bp) else {
    "wall_clock": "not measured", "peak_rss_per_process_mb": "?", "lean_num_threads": "?", "machine": "?",
    "modules_built": "?", "lean_toolchain": open(os.path.join(ROOT, "lean-toolchain")).read().strip()}

sp = os.path.join(RES, "spot-check.json")
if os.path.exists(sp):
    c["spot"] = json.load(open(sp))
    c["spot"]["total"] = sum(c["spot"]["sampled"].values())
    if c["spot"]["date"] != c["date"]:
        sys.exit("results/spot-check.json is from another snapshot: rerun tools/spot_check.py")
a, v, m = c["in_articles"], c["in_visas"], c["in_amending_articles"]
pct = lambda x, y: f"{100 * x / y:.1f}" if y else "?"
it = a.get("number_in_text", {})
found = lambda st: it.get(st, {}).get("found", 0)
looked = lambda st: it.get(st, {}).get("looked_for", 0)
nat = c["texts_in_force_by_nature"]
c["snapshot_info"] = {
    "archives": len(snap["archives"]),
    "global": snap["archives"][0]["name"],
    "last": snap["archives"][-1]["name"],
    "gb": f"{sum(x['size'] for x in snap['archives']) / 1e9:.2f}",
}
c["d"] = {
    "articles_total": c["articles_in_force"] + c["articles_not_in_force"],
    "sections_total": c["sections_in_force"] + c["sections_not_in_force"],
    "stale_pct": pct(a["stale_id"], a["checked_by_kernel"]),
    "dead_pct": pct(a["dead"], a["checked_by_kernel"]),
    "ok_pct": pct(a["resolve_in_force"], a["checked_by_kernel"]),
    "not_kernel": c["tagged_references_total"] - c["checked_by_kernel"],
    "whole_text_internal": a["internal_whole_text"] + v["internal_whole_text"] + m["internal_whole_text"],
    "untargeted_total": c["not_checkable"]["untargeted"],
    "dead_found": found("dead"), "dead_looked": looked("dead"), "dead_found_pct": pct(found("dead"), looked("dead")),
    "dead_not_found": looked("dead") - found("dead"),
    "ok_found": found("ok"), "ok_looked": looked("ok"), "ok_found_pct": pct(found("ok"), looked("ok")),
    "dangling_found": found("dangling"), "dangling_looked": looked("dangling"),
    "absent_found": found("text-not-in-force"), "absent_looked": looked("text-not-in-force"),
    "absent_found_pct": pct(found("text-not-in-force"), looked("text-not-in-force")),
    "arretes": nat.get("ARRETE", 0), "decrets": nat.get("DECRET", 0), "lois": nat.get("LOI", 0),
    "ordonnances": nat.get("ORDONNANCE", 0), "lois_organiques": nat.get("LOI_ORGANIQUE", 0),
    "other_natures": c["texts_in_force"] - sum(nat.get(k, 0) for k in ("ARRETE", "DECRET", "LOI", "ORDONNANCE", "LOI_ORGANIQUE", "CODE")),
    "dead_abroge": c["dead_targets_in_articles_by_state"].get("ABROGE", 0),
    "dead_transfere": c["dead_targets_in_articles_by_state"].get("TRANSFERE", 0),
    "dead_aucun": c["dead_targets_in_articles_by_state"].get("non renseigné", 0),
    "dead_other": a["dead"] - sum(c["dead_targets_in_articles_by_state"].get(k, 0) for k in ("ABROGE", "TRANSFERE", "non renseigné")),
    "lean_modules": c["lean"]["number_modules"] + c["lean"]["data_modules"] + c["lean"]["check_modules"] + 4,
    "notes_both_sides": c["data_notes"].get("text directories present on both sides", 0),
    "notes_two_versions": c["data_notes"].get("texts with two versions in force (the later one is used)", 0),
    "notes_version_id": c["data_notes"].get("tags that name a text by a version id instead of its CID", 0),
    "notes_loose_sections": c["data_notes"].get("section files that no file lists (their children are put at the top level)", 0),
}


def fmt(x):
    if isinstance(x, bool):
        return str(x)
    if isinstance(x, int):
        return f"{x:,}"
    if isinstance(x, dict):
        return ", ".join(f"{k} {fmt(y)}" for k, y in x.items())
    return str(x)


def get(path):
    x = c
    for p in path.split("."):
        if not isinstance(x, dict) or p not in x:
            sys.exit(f"README template: nothing to fill {{{{{path}}}}} with")
        x = x[p]
    return fmt(x)


def example_theorem(host="JORFTEXT000000571356", block="ext_art_0"):
    """A real theorem from FrLaw/C, shortened: the references of the Constitution to other texts.
    Shown: the first two references, and every reference that is in a fault list."""
    name = f"c_{host}_{block}"
    for p in sorted(os.listdir(os.path.join(ROOT, "FrLaw", "C"))):
        src = open(os.path.join(ROOT, "FrLaw", "C", p), encoding="utf-8").read()
        d = re.search(rf"^noncomputable def {name} : List ERef := \[⟨(.*)⟩\]$", src, re.M)
        t = re.search(rf"^theorem {name}_ok : (.*) = (⟨.*⟩) := by decide \+kernel$", src, re.M)
        if d and t:
            refs = d.group(1).split("⟩, ⟨")
            faults = set(re.findall(r"\((\d+), (\d+), (\d+)", t.group(2)))
            key = lambda r: tuple(re.findall(r"nat_lit (\d+)", r)[i] for i in (0, 1, 2))
            lines, gap = [], False
            for i, r in enumerate(refs):
                if i < 2 or key(r) in faults:
                    lines.append("⟨" + r + "⟩")
                    gap = False
                elif not gap:
                    lines.append("...")
                    gap = True
            return (f"-- FrLaw/C/{p}: the {len(refs)} references of the Constitution to other texts\n"
                    f"noncomputable def {name} : List ERef :=\n  [" + ",\n   ".join(lines) + "]\n"
                    f"theorem {name}_ok :\n    {t.group(1)} =\n      {t.group(2)} := by decide +kernel")
    sys.exit(f"README template: no theorem {name} in FrLaw/C")


MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
y, mth, day = c["date"].split("-")
c["d"]["date_fr"] = f"{'1er' if int(day) == 1 else int(day)} {MOIS[int(mth) - 1]} {y}"
c["d"]["top_dead"] = ", ".join(f"{x['titre']} ({x['references']:,})" for x in c["dead_targets_in_articles_by_text"][:6])
au = c["build"].get("axiom_audit")
c["d"]["axioms_audit"] = (
    f"`tools/audit_axioms.lean` walks these theorems and the auxiliary ones Lean derives from them, "
    f"{au['theorems']:,} in all, and finds none" if au and not au["axioms"]
    else "checked on samples with `#print axioms`; `tools/audit_axioms.lean` walks them all")
if au and au["axioms"]:
    sys.exit(f"the axiom audit found axioms: {au['axioms']}")
tpl = open(os.path.join(ROOT, "tools", "README.template.md"), encoding="utf-8").read()
tpl = tpl.replace("EXAMPLE_THEOREM", example_theorem())
# `{{fr:path}}`: the same value written the French way (a narrow no-break space between thousands)
out = re.sub(r"\{\{(fr:)?([\w.\-]+)\}\}",
             lambda mo: get(mo.group(2)).replace(",", "\u202f") if mo.group(1) else get(mo.group(2)), tpl)
open(os.path.join(ROOT, "README.md"), "w", encoding="utf-8").write(
    "<!-- Generated from tools/README.template.md by tools/render_readme.py. Edit the template. -->\n" + out)
print("README.md written")
