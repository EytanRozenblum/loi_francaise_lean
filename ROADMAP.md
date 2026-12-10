# Roadmap

Nothing here is promised. These are the next things worth doing, roughly in order of value.

1. **Hand review of the dangling list.** The list is short enough to be read in full. Each row
   needs one of three verdicts: stale reference in the law, stale tag in the database, or
   mistake here. See [CONTRIBUTING.md](CONTRIBUTING.md).

2. **Tell stale law from stale tags, with a measured error rate.** `tools/generate.py` already
   looks for the cited number in the words of the citing article. It is a pattern finder; its
   precision and recall have not been measured on a hand-judged sample. Do that, and publish the
   sample.

3. **Former numbers in the kernel.** When an article was renumbered (R. 6332-20 became
   D. 6332-20), a reference that names the old number and an identifier that is gone is listed as
   dangling, with a note saying what became of the article. The note comes from the generator.
   Give each text a third index, old number to node, and let the kernel prove it.

4. **Where did the repealed article go?** LEGI records what replaced a recodified article
   (`CONCORDANCE` and `TRANSFERE` links). For each dead reference, give the article that took
   over, when the database names one.

5. **History.** Only the law as it stands on the snapshot date is checked. Many dead references
   were correct when written. Checking each reference against the version in force when the
   citing version began needs the dates LEGI already gives; it is mostly a modelling question.

6. **References that are not tagged.** About one tagged reference in twelve has words but no
   identifier (`untargeted`), and LEGI does not tag every citation in the first place. A
   textual layer could find them. The Dutch project measured 8% to 15% precision for its own
   attempt; start from that negative result.

7. **Other collections.** The Journal officiel as published (JORF), collective agreements (KALI),
   case law, and EU law that French texts cite. Each has its own identifiers and its own dump.

8. **Host the archives.** The DILA keeps only the latest full dump and the daily files after it,
   so a given snapshot stops being downloadable after a while. Hosting the archives listed in
   `results/snapshot.json`, with their checksums, would make every snapshot reproducible for
   good. The Licence Ouverte allows it.
