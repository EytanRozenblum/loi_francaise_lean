# Contributing

Thanks for looking. The most useful help needs no programming: checking results against the
official text.

## Report a finding

Use the **Finding** issue template. It asks for:

- the text (its identifier, for example `LEGITEXT000006070721` for the Code civil) and the
  article the reference is in;
- the tag, as written in `results/dangling-refs.md`;
- the link (from `results/dangling-refs.md`, or legifrance.gouv.fr);
- why you think it is a real stale reference in the law, a stale tag in the database, or a
  mistake in this project.

All three are welcome. A false positive (a "dangling" or "dead" reference whose target does
exist and is in force) is a bug here and will be fixed and listed in
[CORRECTIONS.md](CORRECTIONS.md).

To check a reference yourself: open its link on Légifrance and read the article. On an article's
page, Légifrance lists the tags under "Liens relatifs", in the list "Cite". Three questions, in
order:

1. Does the article really cite that text and that number? If not, the tag is wrong or left
   over from an earlier version of the article: a fault of the database, not of the law.
2. Does the cited article exist in the cited text today?
3. Is it in force? Légifrance marks a repealed article "abrogé" and shows its end date.

## Change the code

- Python 3.10 or later, standard library only. Lean 4 core only (no Mathlib), toolchain pinned in
  `lean-toolchain`.
- Never edit generated files by hand: `FrLaw/Num/`, `FrLaw/D/`, `FrLaw/C/`, `FrLaw/Index.lean`,
  `FrLaw/Num.lean`, `FrLaw.lean`, `results/` and `README.md`. Change `tools/` (and
  `tools/README.template.md` for the README), then regenerate as in
  [REPRODUCE.md](REPRODUCE.md).
- Every decision about what counts as a text in force, a node or a reference is in
  `tools/generate.py`; every definition the kernel evaluates is in `FrLaw/Basic.lean`. If you
  change one, say in the pull request how the numbers in `results/counts.json` move, and add a
  row to [CORRECTIONS.md](CORRECTIONS.md).
- Before opening a pull request:

  ```sh
  python3 -I tools/check_lean_source.py   # no sorry / native_decide / axioms
  python3 -I tools/check_counts.py        # counts.json agrees with the CSVs
  lake build $(python3 -I tools/smoke_modules.py)   # four key texts and what they cite, 10 minutes
  ```

  CI runs the same. The full build (`sh tools/build.sh`) can be started by hand from the Actions
  tab ("Full build").

## Ground rules

- Be polite to the government server: `tools/fetch.py` downloads each archive once, over a few
  connections, and never fetches a file it already has. Keep it that way. Do not script
  legifrance.gouv.fr: it is not an API, and it turns automated browsers away.
- This is not legal advice and not an official version of the law. Keep wording neutral: a
  dangling or dead reference is a fact about the data, not a judgement about the legislator or
  about the DILA.
