#!/usr/bin/env python3
"""Check that no Lean file weakens the proofs.

  python3 -I tools/check_lean_source.py

Comments and string literals are blanked first (titles of laws contain words like "extern").
Then, in every Lean file of the library, none of these may occur:

    sorry, admit, native_decide, axiom, implemented_by, extern, unsafe, opaque, partial

And every generated module (FrLaw/Num, FrLaw/D, FrLaw/C, FrLaw/Index.lean) may contain only
imports, options, namespaces, `noncomputable def` data and theorems, where a theorem is either

    theorem <name> : <statement> := by decide +kernel

or, for the well-formedness of a large text, a term built only from the lemmas of
FrLaw/Basic.lean that put kernel-checked pieces together:

    theorem wf_<text> : <text>.wf = true := Texte.wf_of (by decide +kernel) ... <piece>_ok ...

So the hand-written file FrLaw/Basic.lean is the only place where a definition, a lemma or the
`n!` notation can be changed.
"""
import glob, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORBIDDEN = re.compile(r"(?<![\w.'])(sorry|admit|native_decide|axiom|implemented_by|extern|unsafe|opaque|partial)(?![\w'])")
# strings first, so that "--" or "/-" inside a string is not taken for a comment
BLANK = re.compile(r'"(?:[^"\\]|\\.)*"|/-.*?-/|--[^\n]*', re.S)
ALLOWED_LINE = re.compile(r"^(import |set_option |namespace |open |end |noncomputable def |theorem |$)")
DECIDE = ":= by decide +kernel"
# what may follow `:=` in a glued well-formedness proof
GLUE_TOKEN = re.compile(r"Texte\.wf_of|Tree\.all_node|Ix\.all_node|\(by decide \+kernel\)|rfl|t_[A-Z]{8}\d{12}_[nk]_\d+_ok|[()\s]")


def code_only(src):
    """Lean source with comments removed and string literals emptied (line breaks kept)."""
    def repl(m):
        t = m.group(0)
        return '""' if t[0] == '"' else "\n" * t.count("\n")
    return BLANK.sub(repl, src)


def main():
    lib = os.path.join(ROOT, "FrLaw")
    files = sorted(glob.glob(os.path.join(lib, "**", "*.lean"), recursive=True)) + [os.path.join(ROOT, "FrLaw.lean")]
    bad, theorems, glued = [], 0, 0
    for p in files:
        rel = os.path.relpath(p, ROOT)
        code = code_only(open(p, encoding="utf-8").read())
        for m in FORBIDDEN.finditer(code):
            bad.append(f"{rel}:{code.count(chr(10), 0, m.start()) + 1}: `{m.group(1)}`")
        if rel == os.path.join("FrLaw", "Basic.lean"):
            continue
        for ln, line in enumerate(code.split("\n"), 1):          # the generator writes one command per line
            if not ALLOWED_LINE.match(line):
                bad.append(f"{rel}:{ln}: unexpected command `{line[:40]}`")
            elif line.startswith("theorem "):
                theorems += 1
                line = line.rstrip()
                if line.endswith(DECIDE) and line.count(":=") == 1:
                    continue
                head, _, proof = line.partition(":= ")
                if re.fullmatch(r"theorem wf_(t_[A-Z]{8}\d{12}) : \1\.wf = true ", head) and not GLUE_TOKEN.sub("", proof):
                    glued += 1
                else:
                    bad.append(f"{rel}:{ln}: theorem not proved `by decide +kernel` nor by the gluing lemmas")
    if bad:
        print("\n".join(bad[:50]))
        print(f"{len(bad)} problem(s)")
        sys.exit(1)
    print(f"ok: {len(files)} Lean files, {theorems:,} generated theorems: {theorems - glued:,} proved "
          f"`by decide +kernel`, {glued:,} put together from such pieces; "
          "no sorry/admit/native_decide/axiom/implemented_by/extern/unsafe/opaque/partial")


if __name__ == "__main__":
    main()
