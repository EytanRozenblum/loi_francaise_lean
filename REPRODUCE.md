# Reproduce from scratch

Everything generated here comes from the LEGI open data of the DILA. Nothing about the law is
typed by hand; only the conversion code is.

What you need: macOS or Linux, Python 3.10 or later (standard library only; run here with 3.13),
about 12 GB of free disk (Lean toolchain 3 GB, download 1.5 GB, database 3 GB, build output
2.2 GB) and 2 GB of RAM per Lean job. No Mathlib.

## 1. Toolchain

```sh
# Lean via elan, installed in ~/.elan (no sudo). The version is pinned in lean-toolchain.
curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o /tmp/elan-init.sh
sh /tmp/elan-init.sh -y --default-toolchain none --no-modify-path
export PATH="$HOME/.elan/bin:$PATH"
elan toolchain install "$(cat lean-toolchain)"
```

To keep the toolchain inside the project instead, `export ELAN_HOME="$PWD/.elan"` first, and put
`$PWD/.elan/bin` on the `PATH` in place of `$HOME/.elan/bin`. `tools/build.sh` uses `.elan/` in
the project when it is there.

## 2. Check the committed results without downloading anything

The generated Lean files and the results are committed, so you can check them straight away:

```sh
python3 -I tools/check_lean_source.py                  # no sorry / native_decide / axioms
python3 -I tools/check_counts.py                       # counts.json agrees with the CSVs
lake build $(python3 -I tools/smoke_modules.py)        # four key texts and what they cite: 10 minutes
sh tools/build.sh                                      # everything
```

`lake build` passes only if every `decide +kernel` theorem holds, that is, if every stated fault
list is exactly right. To see it fail, change one number in a fault list of a file under
`FrLaw/C/` and build that module.

## 3. Download (1.5 GB, about a quarter of an hour)

```sh
python3 -I tools/fetch.py list     # what the server offers now
python3 -I tools/fetch.py get      # the latest full dump and every daily file after it
```

The server serves about 0.4 MB/s per connection; the full dump is fetched over four
(`--connections`). Resumable: rerun the same command and it continues where it stopped. Set `LFL_CONTACT` to put a
contact address in the User-Agent. The archives go to `.cache/legi/` (git-ignored), with their
SHA-256 in `.cache/legi/manifest.json`.

**The same snapshot, or a newer one?** The server keeps only the latest full dump and the daily
files that follow it. While the full dump of this repository's snapshot is still there
(`results/snapshot.json` lists every archive with its size and SHA-256),

```sh
python3 -I tools/fetch.py get --until 20261209-215857
```

fetches exactly the archives used here, and steps 4 to 6 give byte-identical files. Once the
DILA has published a new full dump, the old one is gone: a run then describes the law of a later
day, and the numbers move with the law. Hosting the archives is on the [roadmap](ROADMAP.md).

## 4. Load (about a quarter of an hour)

```sh
python3 -I tools/load.py           # archives -> .cache/legi.sqlite (about 3 GB)
```

Reads the tar streams directly; nothing is unpacked to disk. The full dump holds about 2.4
million XML files. Daily files are applied in order: what they list as removed is removed, then
their documents replace older copies.

## 5. Generate (about two minutes)

```sh
python3 -I tools/generate.py       # -> FrLaw.lean, FrLaw/{Index,Num,D,C}, results/
python3 -I tools/render_readme.py  # README.md from tools/README.template.md + results/
# a pilot: python3 -I tools/generate.py --check JORFTEXT000000571356 LEGITEXT000006070721
```

The snapshot date is the day after the last archive, because the evening file of day N already
holds the Journal officiel of day N+1 (`--date` overrides it). Generation is deterministic: the
same database gives byte-identical files (the gzip headers carry no timestamp), and a file whose
content has not changed is not rewritten, so Lake does not rebuild it.

`generate.py` checks the conditions of `Texte.wf` itself before writing anything
(`self_check`). That is a guard against bugs in the generator; the proof is the kernel's.

## 6. Build and check

```sh
sh tools/build.sh                                         # = LEAN_NUM_THREADS=4 lake build, logged
lake env lean tools/audit_axioms.lean > logs/audit.log    # no theorem rests on an axiom
python3 -I tools/spot_check.py                            # a sample, again, with plain SQL
python3 -I tools/build_stats.py                           # logs/ -> results/build.json
python3 -I tools/render_readme.py
```

Lake 5 has no `-j` flag; `LEAN_NUM_THREADS` sets the size of its job pool
(`LEAN_NUM_THREADS=6 sh tools/build.sh`). The last measured full build is in
[`results/build.json`](results/build.json).

Why the build is fast for its size: no check compares strings, every lookup is a search in a
sorted tree, and no single `decide` covers more than a few hundred entries, because the kernel
keeps every step of one `decide` in memory. The first attempt checked a whole code in one
theorem: the Code de commerce took 2.5 GB, and the Code du travail did not finish.
