---
name: Finding
about: Report a dangling or dead reference that is real, or a false positive (a mistake here)
title: "Finding: <text> art. <article>"
labels: finding
---

**Text (identifier):** for example LEGITEXT000006070721 (Code civil)

**Article** (where the reference is):

**Tag** (as written in `results/dangling-refs.md`):

**Link** (row in `results/dangling-refs.md`, or legifrance.gouv.fr):

**What kind of finding is this?**

- [ ] A stale reference in the law: the article really cites something that does not exist or is no longer in force
- [ ] A stale tag in the database: the article does not (or no longer) cite it, but the tag is still there
- [ ] A false positive: the target exists and is in force, so this project got it wrong
- [ ] Not sure

**Why** (what you checked, and what you found):
