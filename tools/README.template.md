# loi_francaise_lean

French law in Lean 4. Every text in force on {{date}} in LEGI, the French government's database
of consolidated law, from the Constitution and the {{codes_in_force}} codes to décrets and
arrêtés, turned into Lean 4 data: its structure and its tagged cross-references. The Lean proof
checker then checks every tagged cross-reference and proves, per text, the exact list of the
references that point at nothing, and of those that point at something that is no longer in
force.

> [!IMPORTANT]
> **This is not an official version of French law.** It is a research project built from the
> government's open data, and it can contain errors. For the authoritative text, always use
> [legifrance.gouv.fr](https://www.legifrance.gouv.fr).

Every count on this page is filled in by `tools/render_readme.py` from
[`results/counts.json`](results/counts.json), which the generator writes. None is typed by hand.

> **En français.** Tous les textes en vigueur au {{d.date_fr}} dans la base LEGI (la
> Constitution, les {{codes_in_force}} codes, {{fr:d.lois}} lois, {{fr:d.ordonnances}}
> ordonnances, {{fr:d.decrets}} décrets, {{fr:d.arretes}} arrêtés) sont transcrits en données
> Lean 4 : la structure de chaque texte et les renvois que la base y a balisés. Le noyau de Lean
> vérifie ensuite {{fr:checked_by_kernel}} renvois et démontre, texte par texte, la liste exacte
> de ceux qui ne mènent nulle part ({{fr:in_articles.dangling}} dans les articles en vigueur) et
> de ceux qui mènent à un article qui n'est plus en vigueur ({{fr:in_articles.dead}}, dont
> {{fr:d.dead_found}} où le numéro de l'article abrogé se lit dans le texte même de l'article
> qui le cite). Ce n'est ni une version officielle du droit français ni un avis juridique : le
> texte qui fait foi est sur [Légifrance](https://www.legifrance.gouv.fr).

## In one minute

- **{{texts_checked}}** texts checked: {{codes_in_force}} codes, {{d.lois}} lois,
  {{d.lois_organiques}} lois organiques, {{d.ordonnances}} ordonnances, {{d.decrets}} décrets,
  {{d.arretes}} arrêtés and {{d.other_natures}} others, the Constitution among them.
- **{{articles_in_force}}** articles in force, in {{sections_in_force}} sections. The
  {{articles_not_in_force}} articles and {{sections_not_in_force}} sections of these texts that
  are no longer in force are kept as well, marked as such.
- **{{tagged_references_total}}** tagged references. The Lean kernel checked
  **{{checked_by_kernel}}** of them.
- In the articles in force, out of {{in_articles.checked_by_kernel}} checked:
  - **{{in_articles.dangling}} dangling references**: the cited text is in force, but nothing
    in it has the identifier the tag gives or bears the article number it names. Full list:
    [`results/dangling-refs.md`](results/dangling-refs.md).
  - **{{in_articles.dead}} dead references**: the cited article or section exists, but no
    version of it is in force on {{date}}.
  - {{in_articles.text_not_in_force}} references to a text that is itself no longer in force.
  - {{in_articles.stale_id}} references ({{d.stale_pct}}%) whose tag gives an identifier that
    no longer exists in the database. All but {{in_articles.dangling}} of them still lead
    somewhere through the article number.

## What is Lean, and why use it for law?

[Lean](https://lean-lang.org) is a *proof checker*: a program that accepts a claim only if
every step can be checked mechanically. Mathematicians use it to check proofs that are too
long to check by hand.

Here it does a much simpler job. French law is full of references: "dans les conditions prévues
à l'article L. 122-4 du code de l'environnement". The official database, LEGI, attaches to each
article the list of what it cites. This project writes down the structure of every text (its
sections and articles, in force or not) and every such tag as data. It then states, for each
text, "these are exactly the references that point at nothing, and these are exactly the ones
that point at something repealed". Lean checks that statement against the data. If a single
reference is missing from a list, or listed when it should not be, the check fails.

Why bother, when a script could do the same? A script could. The point is that the claim is
checked by a small, well-studied checker (the Lean kernel), not by trusting the program that
produced it, and the claims are public data that anyone can recheck.

It does **not** interpret law. Lean sees identifiers and numbers, not meaning.

### What the check proves

- A reference counted as resolving lands on an article or section of the cited text of which a
  version **is in force** on {{date}}.
- A reference listed as dead lands on one of which **no version is in force**. The list gives
  the state LEGI records for it (`abroge`, `transfere`, `perime`, ...).
- A reference listed as dangling lands on **nothing**: the kernel itself searched the cited
  text for the identifier, then for the article number, and found neither.
- A reference listed as citing a text not in force names a text that is **not among the
  {{texts_in_force}} texts in force**. Again the kernel searched.
- The lists are exact: nothing is left out and nothing is added.
- For every text, its two indexes (by identifier, by article number) are sorted and agree with
  its structure. That is what makes "not found" a proof and not a claim: see
  [What is new here](#what-is-new-here).

### What it does not prove

- That a resolving reference points at the provision the legislator **meant**.
- That the tags are right. A tag can be left over from an earlier version of the article, and
  LEGI does not tag every citation. Whether the article's words really cite the number is a
  separate question, answered below by a pattern finder and not by the kernel
  ([Is the number in the text?](#is-the-number-in-the-text-a-pattern-finder-not-checked)).
- That a dead reference is a mistake. A transitional provision cites repealed law on purpose.
- Anything about the meaning, the spirit or the fairness of a rule. Interpretation stays with
  people: lawyers, courts, the legislator.
- That the Lean data is a faithful copy of LEGI. The conversion is done by
  `tools/load.py` and `tools/generate.py`; the kernel checks the data they produce, not the
  programs. The same goes for which articles are in force: the generator reads the states and
  dates, the kernel takes the result as given.
- That LEGI itself is right. The check is only as good as the DILA's data.

## Results

References in the articles in force (articles that stand on their own, `TYPE` `AUTONOME`),
proved by the Lean kernel:

| Class | Count |
|---|---:|
| Checked | {{in_articles.checked_by_kernel}} |
| Resolve to an article or section in force | {{in_articles.resolve_in_force}} ({{d.ok_pct}}%) |
| **Dangling: within the same text** | **{{in_articles.internal_dangling}}** |
| **Dangling: to another text in force** | **{{in_articles.external_dangling}}** |
| **Dangling in total** | **{{in_articles.dangling}}** |
| **Dead: within the same text** | **{{in_articles.internal_dead}}** |
| **Dead: to another text in force** | **{{in_articles.external_dead}}** |
| **Dead in total** | **{{in_articles.dead}}** ({{d.dead_pct}}%) |
| To a text not in force (separate, neither dangling nor dead) | {{in_articles.text_not_in_force}} |
| Identifier gone from the database (most are found by number) | {{in_articles.stale_id}} |
| Found by identifier, but the article now bears another number | {{in_articles.renumbered}} |

**What the {{in_articles.dangling}} dangling references are.** The class is the kernel's;
the breakdown is the generator's, from LEGI's version history.

| | Count |
|---|---:|
| The number was that of an article that has since been renumbered (R. 6332-20 of the Code du travail is now D. 6332-20) | {{in_articles.dangling_former_number}} |
| No version of any article of the cited text ever bore the number (mostly articles of old laws, cited in their original version, that the consolidated text does not have) | {{in_articles.dangling_number_never_borne}} |
| The tag gives an identifier that is gone and no number | {{in_articles.dangling_no_number}} |
| The tag names a section whose identifier is gone | {{in_articles.dangling_section}} |

**What the {{in_articles.dead}} dead references point at.** By the state LEGI records:
`ABROGE` {{d.dead_abroge}}, `TRANSFERE` (moved to another number) {{d.dead_transfere}}, no
state (an article that only amended other texts) {{d.dead_aucun}}, others {{d.dead_other}}.
By text, the most cited: {{d.top_dead}}.

**References to a text that is not in force are not counted as dangling or dead.** They cite
a repealed text, which repealing and transitional provisions do on purpose, or a text that LEGI
does not hold in consolidated form. The report gives, for each, the state and end date LEGI
records for the text.

Files:

- [`results/dangling-refs.md`](results/dangling-refs.md): readable list with links (at most
  2,000 rows per section).
- [`results/dangling-refs.csv.gz`](results/dangling-refs.csv.gz): every dangling reference,
  every dead one, and every reference to a text not in force.
- [`results/all-tagged-refs.csv.gz`](results/all-tagged-refs.csv.gz): every tagged reference
  with its class and status.
- [`results/theorems.csv.gz`](results/theorems.csv.gz): every reference theorem and the size of
  its fault lists.
- [`results/counts.json`](results/counts.json): all the numbers.
- [`results/snapshot.json`](results/snapshot.json): the archives used, with their SHA-256.

### Is the number in the text? (a pattern finder, not checked)

A tag is the database's claim that an article cites something. Is the citation really in the
article's words? `tools/generate.py` looks for the cited article number in the text of the
citing article, written the way texts write it (`L. 122-4` for LEGI's `L122-4`). This is a
pattern finder, not a proof, none of its numbers are in any total above, and its error rate has
not been measured on a hand-judged sample.

| References in the articles in force, to an article | Number looked for | Found in the text |
|---|---:|---:|
| Resolving to an article in force | {{d.ok_looked}} | {{d.ok_found}} ({{d.ok_found_pct}}%) |
| Dead | {{d.dead_looked}} | {{d.dead_found}} ({{d.dead_found_pct}}%) |
| Dangling | {{d.dangling_looked}} | {{d.dangling_found}} |
| To a text not in force | {{d.absent_looked}} | {{d.absent_found}} ({{d.absent_found_pct}}%) |

Read it this way. Where the number is found, the article's own words cite it: for a dead
reference, the law as written points at a repealed article. Where it is not found
({{d.dead_not_found}} of the dead references), either the article cites it in a way the
pattern misses (a range, "les articles suivants", a number without the word "article"), or the
tag is left over from an earlier version of the article and the fault is in the database, not
in the law. The column `in_text` of the CSV files says which is which, row by row.

### Checked by hand

Checked on 2026-12-10 against the official XML: the words of the citing article, its tags, and
every version LEGI holds of the cited number. Not checked on legifrance.gouv.fr, which turns
automated browsers away; each line gives the identifiers to look up there. These six were
picked to show each kind of outcome, not drawn at random.

1. *Constitution du 4 octobre 1958*, art. 76 (`LEGIARTI000006527592`): "les personnes
   remplissant les conditions fixées à l'article 2 de la loi n° 88-1028 du 9 novembre 1988".
   LEGI holds one version of that article 2 (`LEGIARTI000006385488`), repealed on 1999-03-21.
   **Dead.** The vote the article organises was to be held before 31 December 1998: the
   provision is spent, not mistaken.
2. *Code pénal*, art. R. 722-5 (`LEGIARTI000006419638`): "L'article R. 131-25 est rédigé comme
   suit". Article R. 131-25 (`LEGIARTI000006419389`) was repealed on 2022-05-01. **Dead**: an
   overseas adaptation of an article that is gone.
3. *Décret n° 2010-1116 du 22 septembre 2010*, art. 48 (`LEGIARTI000022846384`): "la dévolution
   des biens prévue à l'article R. 6332-20 du code du travail". The identifier in the tag
   (`LEGIARTI000018498544`) is not in LEGI, and no article of the Code du travail bears the
   number R. 6332-20: the article is now D. 6332-20. **Dangling.** The same article cites
   "l'article L. 6332-7 du code du travail", repealed on 2019-01-01: **dead**.
4. *Arrêté du 31 décembre 1982* (`LEGITEXT000006070771`), art. 1 (`LEGIARTI000006428504`): "la
   société Télévision française 1 créée par l'article 8 de la loi du 7 août 1974". The tag
   points at the article as first published (`JORFARTI000001496381`); the consolidated loi
   n° 74-696 in LEGI has no article 8, in any version. **Dangling.**
5. *Code général des impôts*, art. 1655 septies (`LEGIARTI000046868436`): the tag says
   "art. 182" and gives an identifier that is not in LEGI (`LEGIARTI000048196833`); the words
   say "l'article 182 B". There is no article 182. **Dangling**, and the pattern finder does
   not find "182" in the text: the tag is wrong, not the law.
6. *Code civil*, art. 2375 (`LEGIARTI000044071552`): 18 tags to articles of the Code du
   travail (L. 122-14-4, L. 143-10, ...), all repealed, most of them on 2008-05-01. All
   **dead**. But the article reads, in full: "Les sûretés sur les immeubles sont les
   privilèges, le gage immobilier et les hypothèques. La propriété de l'immeuble peut également
   être retenue ou cédée en garantie." It cites nothing. The same 18 tags sit on its two
   earlier versions (2006 and 2010); the version of 2022 rewrote the article and the tags
   stayed. The pattern finder finds none of the 18 numbers in the text.

### Checked again without the generator

The kernel proves the fault lists against the Lean data; it cannot tell whether the generator
built that data correctly from LEGI. `tools/spot_check.py` therefore answers the same questions
again for a sample of references to articles, with plain SQL on the database and none of the
generator's model: {{spot.sampled.ok}} that resolve, {{spot.sampled.dead}} dead, all
{{spot.sampled.dangling}} dangling ones and {{spot.sampled.text-not-in-force}} to a text not in
force, {{spot.total}} in all. Disagreements: **{{spot.disagreements}}**. Its `--self-test`
turns 500 right rows into wrong ones and requires that it report every one of them.

### Kept apart, never added to the counts above

| Class | References | Checked by the kernel | Dangling | Dead | To a text not in force |
|---|---:|---:|---:|---:|---:|
| Visas | {{in_visas.references}} | {{in_visas.checked_by_kernel}} | {{in_visas.dangling}} | {{in_visas.dead}} | {{in_visas.text_not_in_force}} |
| Amending articles in force | {{in_amending_articles.references}} | {{in_amending_articles.checked_by_kernel}} | {{in_amending_articles.dangling}} | {{in_amending_articles.dead}} | {{in_amending_articles.text_not_in_force}} |

- **Visas.** "Vu le code de l'environnement, notamment son article L. 122-4" states the legal
  basis of a décret or an arrêté as it stood on the day of signature, so a later repeal makes it
  stale by design. LEGI attaches these tags to the text, not to an article. Checked by the
  kernel in separate theorems.
- **Amending articles.** Articles that LEGI marks as amending other texts, wholly or in part
  (`TYPE` `PARTIELLEMENT_MODIF` or `ENTIEREMENT_MODIF`) and that are in force. Their references
  point into the amended text as it stood then. Checked in separate theorems. Articles that
  only amend, and to which LEGI gives no state and no dates, are not in force and are not hosts
  at all.
- **Untargeted tags: {{d.untargeted_total}}.** The tag has words ("CGI 153", "Arrêté
  2001-08-21 annexe") but no identifier. That is a gap in the tagging, not a dangling
  reference, and nothing can be checked.
- **Other collections: {{not_checkable.other_collection}}.** Tags that name a collective
  agreement or an issue of the Journal officiel, which are not in LEGI.
- **An article citing its own text as a whole: {{d.whole_text_internal}}.** Nothing to resolve.

## How it works

1. **Download.** `tools/fetch.py` fetches the full LEGI dump and the daily files that follow it
   from the DILA's open-data server: {{snapshot_info.archives}} archives, {{snapshot_info.gb}}
   GB. Each is fetched once.
2. **Load.** `tools/load.py` reads the 2.4 million XML files straight from the tar streams into
   one SQLite file, applying each daily file in order.
3. **Data.** `tools/generate.py` writes one Lean value per text (`FrLaw/D/`): its identifier,
   nature and title, every section and article with its parent, whether it is in force and the
   state LEGI gives it, and two indexes, by identifier and by article number. **The article
   text is not in Lean.** It is not needed for the checks, and every result links to the text
   on Légifrance.
4. **References.** Each tag becomes a Lean value (`FrLaw/C/`): the citing article, the text
   it names, the identifier and the article number it gives.
5. **Proofs.** For each block of at most 400 references, one theorem states the exact fault
   lists, proved by `decide +kernel` using the functions in
   [`FrLaw/Basic.lean`](FrLaw/Basic.lean). The kernel searches the cited text for each target.
   One reference too many or too few in a list fails the build.

`lake build` checks {{lean.theorems}} theorems in {{d.lean_modules}} modules:
{{lean.reference_theorems}} on references, {{lean.well_formed_theorems}} on the well-formedness
of the texts (put together from {{lean.well_formed_pieces}} pieces), {{lean.encoding_theorems}}
on the article numbers and one on the index of texts in force. Core Lean 4 only: no Mathlib, no
`native_decide`, no `sorry`, and no axiom, not even the three that Lean proofs commonly rest
on ({{d.axioms_audit}}). CI checks the sources on every push (`tools/check_lean_source.py`).

A theorem looks like this (shortened here; the references of the Constitution to other texts):

```lean
EXAMPLE_THEOREM
```

Each reference reads: citing article, cited text, that text's data, cited identifier (0 for
the whole text), cited article number. The one fault here is the first example of
[Checked by hand](#checked-by-hand): `6527592` is article 76 (`LEGIARTI000006527592`),
`5000000687687` the loi n° 88-1028 (`JORFTEXT000000687687`), `6385488` its article 2. Five lists: cited texts not in force, dangling, dead (with LEGI's state), identifiers gone but
found by number, and found under another number.

## What counts

Every rule below is in `tools/generate.py` or `FrLaw/Basic.lean`, with the reason beside it.

- **The date.** {{date}}: the day after the last archive, because the evening file of day N
  already holds the Journal officiel of day N+1.
- **In force.** A version (of a text, a section, an article) is in force when LEGI's state is
  `VIGUEUR` or `ABROGE_DIFF` *and* the date lies in its date range. The state alone is not
  enough (LEGI keeps `ABROGE_DIFF` after the planned repeal has taken effect); the dates alone
  are not enough either (some repealed versions have no end date).
- **A text.** One LEGI text, known by its `CID`, in the version in force. {{d.notes_both_sides}}
  texts sit in the database twice, once as in force and once as not; the copy modified last is
  kept. {{d.notes_two_versions}} texts have two versions in force; the later is used.
- **A node.** One section or one article, standing for all its successive versions (LEGI's
  `VERSIONS` lists). It carries the version in force, or else the latest. Articles and sections
  no longer in force stay in the data, so that a reference to them is "dead" and not "dangling".
- **A reference.** A `LIEN` element with `typelien="CITATION"` and `sens="source"`, on an
  article version in force or on the text version in force (its visas).
- **The target.** The text is `cidtexte` ({{d.notes_version_id}} tags give a version identifier
  instead; it is translated). The element is `id`. For an article the number is `num`; when
  `num` is empty it is read from the tag's own text if that ends in "- art. N".
- **Resolving.** By identifier first: any identifier of any version of a node leads to that
  node. If the identifier is not in the text, by article number: the article in force bearing
  that number, or else the one that ended last. If neither, dangling.
- **Article numbers.** Compared exactly as LEGI writes them, except that asterisks are left
  out: `R*123-4` and `R123-4` are one number (the asterisk marks an article that comes from a
  décret en conseil des ministres, and it comes and goes between versions).
- **Internal or external** is decided by the text the tag names, not by the kind of tag.
- **Whole texts.** A tag that names a text and no element resolves if the text is in force.
- **Ranges** ("articles L. 122-1 à L. 122-7"): only what LEGI tags is checked, and each tag is
  one reference. Some ranges are tagged as one reference to the whole text.

## What is new here

The method is that of [lean-dutch-law](https://github.com/degrootruben/lean-dutch-law): law as
plain Lean values, faults as data, per-text `decide` theorems. Three things were done
differently, because French data and this version of Lean asked for it.

- **"Not found" is proved, not claimed.** There, each reference carries the position where its
  target should be and the kernel looks at that position. For a target the generator could not
  find, the position is 0, and the kernel confirms that nothing is there; that the target is
  nowhere else is the generator's word. Here each text has an index sorted by identifier and
  one sorted by article number, the kernel checks that they are sorted and that they agree with
  the structure of the text (`Texte.wf`), and for each reference the kernel does the search
  itself. A dangling reference is one the kernel looked for and did not find.
- **No strings in the kernel.** Every LEGI identifier is a natural number
  (`LEGIARTI000006419280` is `6419280`), and so is every article number (`n!"L122-4"`, with a
  kernel-checked table in `FrLaw/Num/` showing that the notation stands for the encoding of
  the string). In Lean 4.36 the kernel unfolds a string into bytes before it can compare it;
  numbers are compared at once. On a benchmark of 2,000 references this took the check from
  40 seconds to about one.
- **Identifiers first, numbers second.** A Dutch link says "article 120 of this law". A French
  tag says "this identifier", and adds the number. {{d.stale_pct}}% of the identifiers in the
  tags of articles in force are no longer in the database, although an article with that number
  nearly always is: it has other identifiers now. So the number is the fallback, and "the
  identifier is gone" is a class of its own.

One more thing was learned the hard way: the kernel keeps every step of one `decide` in
memory, so the well-formedness of a large code cannot be one `decide`. It is proved subtree by
subtree and put together by a few small lemmas.

## Sources and licence

- **Data:** DILA, base LEGI ("Codes, lois et règlements consolidés"),
  [echanges.dila.gouv.fr/OPENDATA/LEGI](https://echanges.dila.gouv.fr/OPENDATA/LEGI/), listed on
  [data.gouv.fr](https://www.data.gouv.fr/datasets/legi-codes-lois-et-reglements-consolides)
  under the **Licence Ouverte / Open Licence**. Full dump `{{snapshot_info.global}}`, daily
  files up to `{{snapshot_info.last}}`. The DILA has no part in this project.
- **What LEGI holds**, in the DILA's words: the official codes, and "les lois, décrets-lois,
  ordonnances, décrets et une sélection d'arrêtés"; it is "exhaustif pour les lois,
  décrets-lois, ordonnances, décrets depuis 1945". So not every arrêté is here, and neither is
  case law, collective agreements or EU law.
- **Code:** MIT, see [LICENSE](LICENSE). The law and the data derived from it are not covered
  by the MIT licence; details in [LICENSE](LICENSE).

## Reproduce

Downloading ({{snapshot_info.gb}} GB) and loading take about a quarter of an hour each,
generating about two minutes. The last full build, from nothing, took
**{{build.wall_clock}}** with {{build.lean_num_threads}} Lean jobs on a machine with
{{build.machine}}, peaking at {{build.peak_rss_per_process_mb}} MB for the largest Lean process
([`results/build.json`](results/build.json)). Step by step: [REPRODUCE.md](REPRODUCE.md).

## Limits

- Only tagged references are checked. LEGI's tagging is extensive but not complete, and
  {{d.untargeted_total}} tags have no identifier.
- A tag is the database's claim, not the law's. The pattern finder above is the only thing here
  that looks at the words, and it is not checked.
- A resolving reference proves that the target exists and is in force, not that it is the
  provision meant. Alinéas and other subdivisions of an article are not in the data.
- By number, a reference resolves to whatever article bears that number today. After a
  recodification that reuses numbers, that can be a different provision from the one cited.
- References are checked against the law of {{date}}. A reference written when its target was
  in force shows up as dead once the target is repealed. That is the point, but it is not
  always a drafting error.
- Only the current state of each text. No history.
- Which versions are in force, which identifiers belong to which node, and the breakdown of
  the dangling references are computed by Python from LEGI. The kernel proves the fault lists
  against that data; it does not prove the data against LEGI.
- {{d.notes_loose_sections}} section files are linked from nowhere in their text; their articles
  are placed at the top level of the text.
- A snapshot of {{date}}. The law changes every day; these results do not.

## Corrections

Changed numbers are listed in [CORRECTIONS.md](CORRECTIONS.md), old and new side by side.

## Related work

- [degrootruben/lean-dutch-law](https://github.com/degrootruben/lean-dutch-law),
  [richardsondx/lean-canadian-law](https://github.com/richardsondx/lean-canadian-law) and
  [lexifina/lean-us-law](https://github.com/lexifina/lean-us-law) do the same for Dutch,
  Canadian and US law. The method is theirs. This repository is independent work from the
  French official sources, and follows the layout of the Dutch one.
- [Catala](https://catala-lang.org) is a language for writing the computation a statute
  describes side by side with its text. That is complementary: this project checks structure
  and references, not what a rule computes.
- [legi.py](https://github.com/Legilibre/legi.py) loads the same LEGI archives into a database.

## Contributing

Found a false positive, or a dangling reference that is real? Please
[open an issue](CONTRIBUTING.md). Plans are in [ROADMAP.md](ROADMAP.md).
