# Corrections

Every change to a published number is listed here, old and new side by side, with the reason.
The numbers themselves come from [`results/counts.json`](results/counts.json).

## Before first publication

Nothing has been published yet. These are the fixes made while building the first version, so
that the history of the method is visible. Each was found by reading the faults the first runs
reported, not by the build failing: the kernel proves the lists exact for the rules it is given,
and says nothing about whether the rules are the right ones.

### 2026-12-10: article numbers written with an asterisk

- Dangling references in the articles in force: old 477, new 347. References found by
  identifier under another number ("renumbered"): old 3,661, new 267.
- Why: LEGI writes `R*111-1-1` for an article that comes from a décret en conseil des
  ministres, and the later versions of the same article `R111-1-1`. A tag that named the old spelling, with an
  identifier that no longer exists, found no article bearing "its" number. `enc` in
  `FrLaw/Basic.lean` now leaves asterisks out, so the two spellings are one number. Nothing else
  is normalised.

### 2026-12-10: tags that give an article identifier but no number

- Dangling references in the articles in force: old 347, new 339.
- Why: some tags have an identifier and a text such as `Constitution du 4 octobre 1958 - art.
  51-1 (VD)` but an empty `num`. When the identifier is gone, the number is now read from the
  tag's own text. Article 50-1 of the Constitution was listed as citing nothing that exists; it
  cites article 51-1, which is in force.

### 2026-12-10: tags that name a text by a version identifier

- Affects 312 tags. Before the fix they were counted as references to a text that is not in
  force; in the four-text pilot, article 50-1 of the Constitution appeared to cite a
  Constitution that LEGI did not know.
- Why: a text has one identifier for links (`CID`) and one per version (`LEGITEXT...`). A few
  tags put a version identifier where the `CID` belongs. It is now translated.

### 2026-12-10: the snapshot date

- Old: 2026-12-09, the date of the last archive. New: 2026-12-10, the day after.
- Why: the evening file of day N already holds the Journal officiel of day N+1. With the old
  date, 564 article versions that LEGI marks `VIGUEUR` were not yet in force and 709 that it
  marks `ABROGE` still were; with the new date these fall to 17 and 80.

### 2026-12-10: section files that no file lists

- Articles in force that could not be placed in the structure of their text, and were put at
  its top level: old 2,080, new 27.
- Why: in a few texts (two ordonnances of 2025 and 2026 that carry a whole code in annex account
  for almost all of them) the section files exist but nothing links to them. They are now read
  as well.

### 2026-12-10: article versions that sit in two texts

- Tagged references: old 828,090, new 828,143. Checked by the kernel: old 754,126, new 754,170.
- Why: LEGI holds a few texts under two identifiers, and 35 article versions in force belong to
  both copies. Their references were counted for one copy only, whichever came last. Each copy
  is a text in force, so each is now checked.

### 2026-12-10: the same text on both sides

- Affects 704 text directories present both under `..._en_vigueur` and under `..._non_vigueur`.
- Why: LEGI leaves a stale copy behind when a text changes side. Taking the `en_vigueur` copy
  would have kept 261 repealed article versions in force; taking the `non_vigueur` one would
  have dropped 296 that had come into force. The copy modified last is kept
  (`DERNIERE_MODIFICATION`).

### Pilot: how the well-formedness of a text is proved

- Old: one `decide +kernel` per text. New: one per subtree of at most 256 nodes, put together by
  lemmas into one theorem per text.
- Why: the kernel keeps every step of one `decide` in memory. The Code de commerce (11,198
  nodes) took 2.5 GB; the Code du travail (31,429 nodes) did not finish in twenty minutes. In
  pieces it takes 45 seconds.

### Pilot: no strings in the kernel

- Old: article numbers compared as strings, as in the projects this one follows. New: every
  identifier and every article number is a natural number.
- Why: in Lean 4.36 a string literal is unfolded into bytes before the kernel can compare it,
  about a millisecond per comparison. On a benchmark of 2,000 references the check took 40 s
  with strings and about 1 s with numbers.
