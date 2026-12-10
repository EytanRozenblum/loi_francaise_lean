#!/usr/bin/env python3
"""Generate Lean data, kernel-checked reference theorems and results from .cache/legi.sqlite.

  python3 -I tools/generate.py [--date YYYY-MM-DD] [--check CID ...]

`--check` limits which texts get check modules (a pilot); every text they cite still gets a
data module, so external references resolve. Without it every text in force is checked.

Every decision about what counts as a text in force, a node, a reference, and where a
reference must resolve, is in this file and documented in README.md ("What counts").

Reads:   .cache/legi.sqlite (tools/load.py)
Writes:  FrLaw.lean, FrLaw/Index.lean, FrLaw/Num.lean, FrLaw/Num/*, FrLaw/D/*, FrLaw/C/*, results/*
"""
import argparse, collections, csv, datetime, glob, gzip, io, json, os, re, sqlite3, sys, time, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
DB = os.path.join(CACHE, "legi.sqlite")
LIB = os.path.join(ROOT, "FrLaw")
RES = os.path.join(ROOT, "results")

# ---------------------------------------------------------------- what counts

# A version (of a text, a section or an article) is in force on DATE when LEGI's state says
# so and DATE lies in its date range. The state alone is not enough: LEGI keeps the state
# ABROGE_DIFF after the planned repeal date has passed, and VIGUEUR for a version that starts
# later. The dates alone are not enough either: some repealed versions have no end date.
LIVE_ETATS = ("VIGUEUR", "ABROGE_DIFF")

# LEGI identifiers as numbers: code * 10^12 + the twelve digits (see FrLaw/Basic.lean).
E12 = 10 ** 12
CODES = {"LEGIARTI": 0, "JORFARTI": 1, "LEGISCTA": 2, "JORFSCTA": 3, "LEGITEXT": 4, "JORFTEXT": 5}
ID_RE = re.compile(r"^([A-Z]{8})(\d{12})$")

ETATS = {"VIGUEUR": "vigueur", "ABROGE_DIFF": "abrogeDiff", "VIGUEUR_DIFF": "vigueurDiff",
         "ABROGE": "abroge", "MODIFIE": "modifie", "MODIFIE_MORT_NE": "modifieMortNe",
         "PERIME": "perime", "ANNULE": "annule", "TRANSFERE": "transfere", "DISJOINT": "disjoint",
         "DEPLACE": "deplace", "SUBSTITUE": "substitue", "": "aucun"}

# The text of a tag that names an article: "Code civil - art. 1384 (Ab)", "... - art. 3, v. init."
LABEL_NUM = re.compile(r" - art\. (.+?)(?:,? v\. init\.)?(?: \([A-Za-z]*\))?$")

# Where a reference sits. Kept apart, never added together:
#   art    in an article in force that stands on its own (TYPE AUTONOME)
#   modif  in an article in force that LEGI marks as amending other texts, wholly or in part
#   visas  attached to the text itself: what its visas ("Vu ...") cite, as it stood at signature
CONTEXTS = ("art", "modif", "visas")

REF_CHUNK = 400          # references per theorem
DATA_BUDGET = 40000      # tree entries per data module
CHECK_BUDGET = 16000     # references per check module
NUM_MODULE = 4000        # article numbers per FrLaw/Num module
NUM_CHUNK = 250          # article numbers per `encAll` theorem
NODE_CHUNK = 256         # nodes per subtree definition, and per `decide`
IX_CHUNK = 512           # index entries per subtree definition, and per `decide`
WF_GROUP = 1500          # nodes per `wfAll` theorem over small texts
MD_ROWS = 2000           # rows per section of results/dangling-refs.md

# The texts of the smoke build (tools/smoke_modules.py, CI). Their references go first, in check
# modules of their own, so that checking them builds only the data of what they cite and not
# the whole library.
SMOKE = ["JORFTEXT000000571356",   # Constitution du 4 octobre 1958
         "LEGITEXT000006070721",   # Code civil
         "LEGITEXT000006070719",   # Code pénal
         "JORFTEXT000000886460"]   # Loi n° 78-17 du 6 janvier 1978 (Informatique et libertés)


def enc_id(s):
    m = ID_RE.match(s or "")
    if not m or m.group(1) not in CODES:
        return None
    return CODES[m.group(1)] * E12 + int(m.group(2))


def canon(s):
    """Two article numbers are the same when they differ only by asterisks: LEGI writes `R*123-4`
    for an article that comes from a décret en conseil des ministres, and later, or elsewhere,
    `R123-4` for the same article. Nothing else is normalised (`enc` in FrLaw/Basic.lean does
    the same)."""
    return s.replace("*", "")


def enc_num(s):
    k = 1
    for b in canon(s).encode("utf-8"):
        k = k * 256 + b
    return k


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- the model

class Text:
    """One text in force, built from its `texte/struct` and `section_ta` files."""
    __slots__ = ("cid", "ecid", "vid", "nature", "titre", "titrefull", "nodes", "ids", "nums", "former",
                 "codes", "hosts", "stats", "name", "module")


class Model:
    def __init__(self, date=None):
        self.db = sqlite3.connect(DB)
        self.snapshot = self.db.execute("SELECT v FROM meta WHERE k='snapshot'").fetchone()[0]
        self.archives = json.loads(self.db.execute("SELECT v FROM meta WHERE k='archives'").fetchone()[0])
        # The evening increment of day N already holds the Journal officiel of day N+1, so the
        # database stands as the law of the day after its last stamp.
        stamp = datetime.datetime.strptime(self.snapshot[:8], "%Y%m%d").date()
        self.date = date or (stamp + datetime.timedelta(days=1)).isoformat()
        self.notes = collections.Counter()

    def live(self, etat, debut, fin):
        return etat in LIVE_ETATS and debut <= self.date < fin

    # ---- texts
    def load_texts(self):
        db = self.db
        # A text directory can sit in both `.._en_vigueur` and `.._non_vigueur` (a few hundred do):
        # LEGI leaves a stale copy behind when a text changes side. Keep the copy written by
        # the latest archive, then the one modified last; if they tie, the `non_vigueur` one
        # (the tie is always a planned repeal that has since taken effect).
        best, sides = {}, collections.Counter()
        for cid, dossier, seq, modif in db.execute("SELECT cid, dossier, max(seq), max(modif) FROM textes GROUP BY cid, dossier"):
            key = (seq, modif, dossier.endswith("non_vigueur"))
            sides[cid] += 1
            if cid not in best or key > best[cid][0]:
                best[cid] = (key, dossier)
        self.notes["text directories present on both sides"] = sum(1 for n in sides.values() if n > 1)
        self.dossier = {c: d for c, (_, d) in best.items()}
        self.versions = collections.defaultdict(list)   # cid -> [(id, nature, etat, debut, fin, titre, titrefull, num, date_texte)]
        self.version_cid = {}
        for row in db.execute("SELECT cid, dossier, id, nature, etat, debut, fin, titre, titrefull, num, date_texte FROM textes"):
            cid, dossier = row[0], row[1]
            if self.dossier[cid] != dossier:
                continue
            self.versions[cid].append(row[2:])
            self.version_cid[row[2]] = cid
        self.in_force = {}                              # cid -> version in force
        for cid, vs in self.versions.items():
            if enc_id(cid) is None or enc_id(cid) < 4 * E12:
                self.notes["text directories whose name is not a text id"] += 1
                continue
            lv = [v for v in vs if self.live(v[2], v[3], v[4])]
            if not lv:
                continue
            if len(lv) > 1:
                self.notes["texts with two versions in force (the later one is used)"] += 1
            self.in_force[cid] = max(lv, key=lambda v: (v[3], v[0]))
        log(f"{len(self.versions):,} texts known, {len(self.in_force):,} in force on {self.date}")

    # ---- structure
    def load_structure(self, wanted):
        """Articles, struct children and section headings of the texts in `wanted`."""
        db, dossier = self.db, self.dossier
        intern = sys.intern
        self.arts = collections.defaultdict(dict)       # cid -> id -> (num, etat, debut, fin, type, versions)
        for d, cid, id_, num, etat, debut, fin, typ, vers in db.execute(
                "SELECT dossier, cid, id, num, etat, debut, fin, type, versions FROM articles"):
            if cid in wanted and dossier[cid] == d:
                self.arts[cid][id_] = (num, intern(etat), intern(debut), intern(fin), intern(typ), vers)
        log(f"{sum(len(a) for a in self.arts.values()):,} article versions in the texts in force")
        self.kids = collections.defaultdict(lambda: collections.defaultdict(list))   # cid -> parent doc -> entries
        for d, cid, parent, pos, kind, id_, chain, debut, fin, etat, num, niv, titre in db.execute(
                "SELECT dossier, cid, parent, pos, kind, id, chain, debut, fin, etat, num, niv, titre FROM enfants ORDER BY dossier, cid, parent, pos"):
            if cid in wanted and dossier[cid] == d:
                self.kids[cid][parent].append((pos, kind, id_, chain, intern(debut), intern(fin), intern(etat), num, titre))
        self.sec_title = {}
        for d, cid, id_, titre in db.execute("SELECT dossier, cid, id, titre FROM sections"):
            if cid in wanted and dossier[cid] == d:
                self.sec_title[id_] = titre
        log("structure loaded")

    def build(self, cid):
        """-> Text. Nodes in document order; one node per section and per article, standing for
        all its versions."""
        v = self.in_force[cid]
        kids, arts, live = self.kids.get(cid, {}), self.arts.get(cid, {}), self.live
        # Roots: the struct of the version in force, then those of the other versions (latest
        # first), so that every identifier LEGI lists for the text is reachable.
        roots = [v[0]] + [x[0] for x in sorted(self.versions[cid], key=lambda x: (x[3], x[0]), reverse=True) if x[0] != v[0]]
        sec_list = collections.defaultdict(list)        # slot key -> [(doc, pos, id, debut, fin, etat, titre)]
        art_list = collections.defaultdict(list)        # article id -> [(doc, pos, debut, fin, etat, num)]
        seen, stack, loose = set(roots), list(reversed(roots)), []
        while True:
            while stack:
                doc = stack.pop()
                for pos, kind, id_, chain, debut, fin, etat, num, titre in kids.get(doc, ()):
                    if kind == "S":
                        sec_list[chain or id_].append((doc, pos, id_, debut, fin, etat, titre))
                        if id_ not in seen:
                            seen.add(id_)
                            stack.append(id_)
                    else:
                        art_list[id_].append((doc, pos, debut, fin, etat, num))
            # A section file that no file lists (a few texts have such a disconnected part): its
            # children are read too, and sit at the top level of the text, after the rest.
            rest = sorted(d for d in kids if d not in seen)
            if not rest:
                break
            self.notes["section files that no file lists (their children are put at the top level)"] += 1
            seen.add(rest[0])
            loose.append(rest[0])
            stack.append(rest[0])

        def pick(cands):
            """The version in force (the latest, if several); else the latest version."""
            lv = [c for c in cands if live(c[1], c[2], c[3])]
            return max(lv, key=lambda c: (c[2], c[0])) if lv else max(cands, key=lambda c: (c[2], c[3], c[0]))

        # ---- section slots: one per `cid` attribute of LIEN_SECTION_TA
        slots = {}                                      # key -> dict
        doc_slot = {}                                   # section version id -> slot key
        for key, lst in sec_list.items():
            by_id = {}
            for doc, pos, id_, debut, fin, etat, titre in lst:
                if doc_slot.setdefault(id_, ("S", key)) != ("S", key):
                    self.notes["section versions listed under two chains (first kept)"] += 1
                    continue
                by_id.setdefault(id_, (id_, etat, debut, fin, titre))
            if not by_id:
                continue
            rep = pick(list(by_id.values()))
            docs = [rep[0]] + [i for i, *_ in sorted(by_id.values(), key=lambda c: (c[2], c[0]), reverse=True) if i != rep[0]]
            slots[("S", key)] = {"kind": "S", "rep": rep[0], "etat": rep[1], "live": live(rep[1], rep[2], rep[3]),
                                 "fin": rep[3], "titre": self.sec_title.get(rep[0]) or rep[4], "docs": docs,
                                 "ids": set(by_id) | {key}, "listings": [l for l in lst if l[2] == rep[0]]}
        # ---- article slots: one per chain of versions (the VERSIONS lists of the article files)
        par = {}

        def find(x):
            r = x
            while par.get(r, r) != r:
                r = par[r]
            while par.get(x, x) != x:
                par[x], x = r, par[x]
            return r

        known = set(art_list) | set(arts)
        extra = collections.defaultdict(set)            # article id -> other ids its file lists as versions
        for id_ in arts:
            for o in arts[id_][5].split():
                if o in known:
                    ra, rb = find(id_), find(o)
                    if ra != rb:
                        par[max(ra, rb)] = min(ra, rb)
                else:
                    extra[id_].add(o)
        chains = collections.defaultdict(list)
        for id_ in known:
            chains[find(id_)].append(id_)
        for root, members in chains.items():
            cands = []
            for id_ in members:
                if id_ in arts:
                    a = arts[id_]
                    cands.append((id_, a[1], a[2], a[3], a[0]))
                else:                                   # listed in a struct, but its file is missing
                    doc, pos, debut, fin, etat, num = art_list[id_][0]
                    cands.append((id_, etat, debut, fin, num))
                    self.notes["article versions listed in a struct without a file"] += 1
            rep = pick(cands)
            ids = set(members)
            for id_ in members:
                ids |= extra.get(id_, set())
            if rep[0] not in art_list:
                self.notes["articles not reachable from the struct of their text (put at its top level)"
                           + (", in force" if live(rep[1], rep[2], rep[3]) else ", not in force")] += 1
            slots[("A", root)] = {"kind": "A", "rep": rep[0], "etat": rep[1], "live": live(rep[1], rep[2], rep[3]),
                                  "fin": rep[3], "num": rep[4], "ids": ids,
                                  "old": {canon(c[4]) for c in cands} - {canon(rep[4]), ""},
                                  "listings": [(d, p, rep[0]) for d, p, *_ in art_list.get(rep[0], ())]}
        # ---- parents: the slot whose document lists the representative version
        rep_docs = {s["rep"] for s in slots.values() if s["kind"] == "S"} | {roots[0]}
        root_rank = {d: i for i, d in enumerate(roots + loose)}
        children = collections.defaultdict(list)
        for key, s in slots.items():
            lst = s["listings"]
            if not lst:
                children[None].append(((len(root_rank), 0, s["rep"]), key))
                continue
            best = min(lst, key=lambda l: (l[0] not in rep_docs, root_rank.get(l[0], len(root_rank))))
            doc, pos = best[0], best[1]
            if doc in root_rank:
                children[None].append(((root_rank[doc], pos, s["rep"]), key))
            else:
                p = doc_slot.get(doc)
                rank = slots[p]["docs"].index(doc) if p and doc in slots[p]["docs"] else 0
                children[p if p != key else None].append(((rank, pos, s["rep"]), key))
        for lst in children.values():
            lst.sort()
        # ---- document order: depth first from the text; a slot left over (a cycle) goes to the top
        order, parent_of, visited = [], {}, set()
        pending = [k for _, k in children[None]]
        while True:
            stack = [(k, None) for k in reversed(pending)]
            while stack:
                key, p = stack.pop()
                if key in visited:
                    continue
                visited.add(key)
                parent_of[key] = p
                order.append(key)
                stack.extend((k, key) for _, k in reversed(children.get(key, ())))
            pending = [k for k in slots if k not in visited][:1]
            if not pending:
                break
            self.notes["sections whose parents form a cycle (moved to the top of their text)"] += 1
        index_of = {key: i for i, key in enumerate(order)}
        t = Text()
        t.cid, t.ecid, t.vid, t.nature, t.titre, t.titrefull = cid, enc_id(cid), v[0], v[1], v[5], v[6]
        t.nodes, t.ids, by_num, former = [], {}, collections.defaultdict(list), {}
        st = collections.Counter()
        for i, key in enumerate(order):
            s = slots[key]
            p = parent_of[key]
            pi = index_of[p] if p is not None else -1
            eid = enc_id(s["rep"])
            if s["kind"] == "S":
                t.nodes.append(("S", eid, s["titre"] or "", pi, s["live"], s["etat"], s["rep"], s["fin"]))
                st["sections_live" if s["live"] else "sections_dead"] += 1
            else:
                t.nodes.append(("A", eid, s["num"], pi, s["live"], s["etat"], s["rep"], s["fin"]))
                st["articles_live" if s["live"] else "articles_dead"] += 1
                if canon(s["num"]):
                    by_num[canon(s["num"])].append(i)
                for o in s["old"]:
                    former.setdefault(o, i)
            for x in s["ids"]:
                e = enc_id(x)
                if e is None:
                    self.notes["version ids of another kind (ignored)"] += 1
                elif e in t.ids and t.ids[e] != i:
                    self.notes["ids listed for two different nodes (first kept)"] += 1
                else:
                    t.ids.setdefault(e, i)
            t.ids[eid] = i                              # the node's own id always leads to it
        # An article number leads to an article in force if one bears it (the first in document
        # order); else to the one that ended last.
        t.nums = {}
        for num, cand in by_num.items():
            lv = [i for i in cand if t.nodes[i][4]]
            t.nums[num] = lv[0] if lv else max(cand, key=lambda i: (t.nodes[i][7], -i))
            if len(lv) > 1:
                st["numbers_borne_by_several_articles_in_force"] += 1
                if len({t.nodes[i][2] for i in lv}) > 1:
                    self.notes["numbers differing only by an asterisk, borne by two articles in force of one text"] += 1
        # Numbers that an earlier version of an article bore and that no article bears now. Not
        # used to resolve anything: only to say, of a dangling reference, what became of its target.
        t.former = {o: i for o, i in former.items() if o not in t.nums}
        t.codes = heap_codes(len(t.nodes))
        t.stats = st
        # ---- hosts: the article versions in force, and the text version for its visas
        t.hosts = {}
        for id_, a in arts.items():
            if live(a[1], a[2], a[3]):
                t.hosts[id_] = "art" if a[4] in ("AUTONOME", "") else "modif"
        t.hosts[v[0]] = "visas"
        return t


# ---------------------------------------------------------------- trees and Lean text

def heap_codes(n):
    """Balanced tree over 0..n-1 (in-order) -> heap code per index (root 1; lowest bit first:
    0 left, 1 right)."""
    codes = [0] * n
    stack = [(0, n, 1, 0)]
    while stack:
        lo, hi, code, depth = stack.pop()
        if lo >= hi:
            continue
        m = (lo + hi) // 2
        codes[m] = code
        stack.append((lo, m, code + (1 << depth), depth + 1))
        stack.append((m + 1, hi, code + (2 << depth), depth + 1))
    return codes


def lean_str(s):
    s = s.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + "".join(c if c.isprintable() else " " for c in s) + '"'


def num_term(s):
    """An article number in Lean: `n!"L122-4"`, the literal `enc "L122-4"`; `0` for none."""
    return "n!" + lean_str(s) if s else "(nat_lit 0)"


def emit_tree(name, typ, items, render, out, chunk):
    """Append `noncomputable def name : typ := <balanced tree>`; subtrees of at most `chunk`
    items become definitions of their own. `render(item)` gives the middle of a `.node`.
    -> the skeleton above those definitions, for the proofs: ("chunk", name) |
       ("node", left, item, right) | ("leaf",), or ("whole",) when there is one definition."""
    counter = [0]

    def inner(lo, hi):
        if lo >= hi:
            return ".leaf"
        m = (lo + hi) // 2
        return f"(.node {inner(lo, m)} {render(items[m])} {inner(m + 1, hi)})"

    def rec(lo, hi):
        if lo >= hi:
            return ".leaf", ("leaf",)
        if hi - lo <= chunk:
            sub = f"{name}_{counter[0]}"
            counter[0] += 1
            out.append(f"noncomputable def {sub} : {typ} := {inner(lo, hi)}")
            return sub, ("chunk", sub)
        m = (lo + hi) // 2
        lt, ls = rec(lo, m)
        rt, rs = rec(m + 1, hi)
        return f"(.node {lt} {render(items[m])} {rt})", ("node", ls, items[m], rs)

    if len(items) > chunk:
        term, sk = rec(0, len(items))
    else:
        term, sk = inner(0, len(items)), ("whole",)
    out.append(f"noncomputable def {name} : {typ} := {term}")
    return sk


def inline_tree(items, render):
    def inner(lo, hi):
        if lo >= hi:
            return ".leaf"
        m = (lo + hi) // 2
        return f"(.node {inner(lo, m)} {render(items[m])} {inner(m + 1, hi)})"
    return inner(0, len(items))


def glue(sk, lemma):
    """The proof that a property holds for a whole tree, from the theorems on its subtrees."""
    if sk[0] == "whole":
        return "(by decide +kernel)"
    if sk[0] == "leaf":
        return "rfl"
    if sk[0] == "chunk":
        return sk[1] + "_ok"
    return f"({lemma} (by decide +kernel) {glue(sk[1], lemma)} {glue(sk[3], lemma)})"


def chunks_of(sk):
    if sk[0] == "chunk":
        yield sk[1]
    elif sk[0] == "node":
        yield from chunks_of(sk[1])
        yield from chunks_of(sk[3])


HDR = "set_option maxRecDepth 100000\nset_option maxHeartbeats 0\nset_option linter.all false\n"
GEN = "-- Generated by tools/generate.py. Do not edit."


WRITTEN = set()


def write_lean(path, text):
    """Write a generated Lean file, leaving it untouched when its content has not changed (so
    that Lake does not rebuild it)."""
    WRITTEN.add(os.path.abspath(path))
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def gz_text(path):
    """Text-mode gzip with a fixed header (no mtime, no file name), so regenerating unchanged
    data gives byte-identical files."""
    raw = open(path, "wb")
    gz = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0)

    class W(io.TextIOWrapper):
        def close(self):
            super().close()
            raw.close()
    return W(gz, encoding="utf-8", newline="")


def legifrance(cid, article=None, code=False):
    """Where Légifrance shows a text, or one article version of it."""
    if article:
        return f"https://www.legifrance.gouv.fr/{'codes' if code else 'loda'}/article_lc/{article}"
    if code:
        return f"https://www.legifrance.gouv.fr/codes/texte_lc/{cid}"
    return f"https://www.legifrance.gouv.fr/loda/id/{cid}"


# ---------------------------------------------------------------- is the number in the text?

SPACES = str.maketrans({"\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u2010": "-", "\u2011": "-"})
_mention = {}


def mention_re(num):
    """A pattern for an article number as texts write it: LEGI's `L122-4` is written `L. 122-4`
    (also `L.122-4`, `L 122-4`, `L.* 122-4`). A number without a letter in front (`12`,
    `199 undecies B`) only counts after the word "article(s)" or "art." in the same clause,
    since bare numbers are everywhere. This is a pattern finder, not a proof."""
    if num not in _mention:
        n = canon(num).strip()

        def flex(x):
            return "".join(r"\s*-\s*" if c == "-" else r"\s+" if c == " " else r"\.?\s*" if c == "." else re.escape(c)
                           for c in x)
        # the number must end there: not "122-41" for "122-4", nor "182 B" or "199 ter" for "182" or "199"
        end = (r"(?![0-9A-Za-z])(?!\s*-\s*\d)"
               r"(?!\s+(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|[a-z]*decies|[a-z]*vicies|(?-i:[A-Z]{1,2}))\b)")
        m = re.match(r"^([A-Za-z]{1,3})\.?\s*(\d.*)$", n)
        if not n:
            rx = None
        elif m:
            letters = "".join(re.escape(c) + r"\.?\s*" for c in m.group(1))       # L. 122-4, L.O. 111-4
            rx = re.compile(r"(?<![0-9A-Za-zÀ-ÿ])" + letters + r"\*?\s*" + flex(m.group(2)) + end)
        elif n.lower().startswith("annexe"):
            rx = re.compile(r"(?i)(?<![0-9A-Za-zÀ-ÿ])" + flex(n) + end)
        else:
            rx = re.compile(r"(?i)\bart(?:icles?|\.)\s[^.;]{0,120}?(?<![0-9A-Za-zÀ-ÿ-])" + flex(n)
                            + (r"(?:er)?" if n == "1" else "") + end)
        _mention[num] = rx
    return _mention[num]


class Words:
    """The words of the citing articles (and visas), from the table `contenus` if the database
    has it. References come grouped by source, so one text is kept at a time."""
    def __init__(self, db):
        self.db, self.key, self.text = db, None, None
        self.ok = bool(db.execute("SELECT name FROM sqlite_master WHERE name='contenus'").fetchone())

    def has(self, dossier, cid, src, num):
        """-> "yes" / "no", or "" when there is no text or no number to look for."""
        if not self.ok or not num:
            return ""
        if self.key != (dossier, cid, src):
            self.key = (dossier, cid, src)
            row = self.db.execute("SELECT texte FROM contenus WHERE dossier=? AND cid=? AND id=?", self.key).fetchone()
            self.text = zlib.decompress(row[0]).decode("utf-8").translate(SPACES) if row else None
        rx = mention_re(num)
        if self.text is None or rx is None:
            return ""
        return "yes" if rx.search(self.text) else "no"


# ---------------------------------------------------------------- references

def classify(M, texts, checked):
    """Read every tagged citation whose source is a host of a checked text. -> (rows, per)
    rows: one dict per tagged reference (for the CSVs)
    per:  cid -> {("int"|"ext", ctx): [reference tuples for Lean]}"""
    # A few article versions sit in two texts (LEGI holds some texts under two identifiers):
    # each is a host in each of them, so hosts are known by text and source.
    host = {}                                           # (cid, source id) -> ctx
    for cid in checked:
        for src, ctx in texts[cid].hosts.items():
            host[(cid, src)] = ctx
    rows, per = [], {cid: collections.defaultdict(list) for cid in checked}
    dossier, in_force, versions = M.dossier, M.in_force, M.versions
    words = Words(sqlite3.connect(DB))
    for d, cid, src, pos, cidtexte, tid, num, nature, label in M.db.execute(
            "SELECT dossier, cid, src, pos, cidtexte, id, num, naturetexte, label FROM liens "
            "WHERE typelien='CITATION' AND sens='source' ORDER BY dossier, cid, src, pos"):
        ctx = host.get((cid, src))
        if ctx is None or dossier[cid] != d:
            continue
        T = texts[cid]
        if ctx == "visas":
            site, site_label = enc_id(src), "visas"
        else:
            site = enc_id(src)
            site_label = "art. " + (M.arts[cid][src][0] or "(sans numéro)")
        pre = tid[:8]
        num_from_label = ""
        if not num and pre.endswith("ARTI"):
            # the tag has an article identifier but no `num`: read the number in the tag's own text
            m = LABEL_NUM.search(label)
            if m:
                num = num_from_label = m.group(1)
        row = {"host": cid, "site": site_label, "site_id": src, "ctx": ctx, "label": label,
               "target_cid": cidtexte, "target_id": tid, "target_num": num, "class": "", "status": "",
               "reason": "", "stale_id": "", "renumbered": "", "resolved_id": "", "resolved_num": "",
               "num_from_label": "yes" if num_from_label else "", "former_number_of": "",
               "in_text": words.has(d, cid, src, num) if pre.endswith("ARTI") else ""}
        rows.append(row)
        tcid = cidtexte
        if tcid and tcid not in versions and tcid in M.version_cid:
            tcid = M.version_cid[tcid]                  # the tag names the text by one of its version ids
            M.notes["tags that name a text by a version id instead of its CID"] += 1
        if pre in ("LEGITEXT", "JORFTEXT"):             # the tag names a whole text
            if not tcid:
                tcid = M.version_cid.get(tid, tid)
            elem = None
        elif pre in ("LEGIARTI", "JORFARTI", "LEGISCTA", "JORFSCTA"):
            elem = enc_id(tid)
        elif not tid:
            row["class"] = "untargeted"                 # the tag has words but no identifier
            continue
        else:
            row["class"] = "other-collection"           # conventions collectives, issues of the JO, ...
            continue
        ecid = enc_id(tcid)
        if ecid is None or ecid < 4 * E12:
            row["class"] = "no-text"                    # an element id without the text it belongs to
            continue
        row["target_cid"] = tcid
        key = enc_num(num) if (canon(num) and elem is not None and elem < 2 * E12) else 0
        internal = tcid == cid
        row["class"] = "internal" if internal else "external"
        if elem is None and internal:
            row["status"] = "whole-text"                # an article citing its own text: nothing to resolve
            continue
        target = texts.get(tcid) if tcid in in_force else None
        if not internal and target is None:
            if tcid in in_force:
                row["status"], row["reason"] = "not-in-build", "target in force but not in this build"
                continue
            row["status"] = "text-not-in-force"
            vs = versions.get(tcid)
            if vs:
                last = max(vs, key=lambda x: (x[3], x[0]))
                row["reason"] = f"{last[5] or tcid}: état {last[2] or 'non renseigné'}" + (
                    f", fin {last[4]}" if last[4] < "2999" else "")
            else:
                row["reason"] = "text not in LEGI (no consolidated version)"
            per[cid][("ext", ctx)].append((site, ecid, None, elem or 0, key if elem else 0, "absent", num))
            continue
        if elem is None:                                # whole text, in force
            row["status"] = "ok"
            per[cid][("ext", ctx)].append((site, ecid, tcid, 0, 0, "ok", ""))
            continue
        # ---- resolve the element: by identifier, then by article number (mirrors Texte.look)
        i, via = target.ids.get(elem), "id"
        if i is None and key:
            i, via = target.nums.get(canon(num)), "num"
        if i is None:
            outcome = "dangling"
            row["status"] = "dangling"
            row["stale_id"] = "yes"
            if pre.endswith("SCTA"):
                row["reason"] = "no section of the text has this identifier"
            elif not num:
                row["reason"] = "no article of the text has this identifier, and the tag gives no number"
            else:
                row["reason"] = f"no article of the text has this identifier or bears the number {num}"
                j = target.former.get(canon(num))
                if j is not None:
                    m = target.nodes[j]
                    row["former_number_of"] = m[6]
                    row["reason"] += (f"; an earlier version of art. {m[2]} bore it "
                                      f"(that article: état {m[5] or 'non renseigné'})")
        else:
            n = target.nodes[i]
            row["resolved_id"] = n[6]
            row["resolved_num"] = n[2] if n[0] == "A" else ""
            outcome = ("ok" if n[4] else "dead") + ("-stale" if via == "num" else "")
            if via == "num":
                row["stale_id"] = "yes"
            if n[4]:
                row["status"] = "ok"
            else:
                row["status"] = "dead"
                row["reason"] = f"target not in force: état {n[5] or 'non renseigné'}" + (
                    f", fin {n[7]}" if n[7] < "2999" else "")
            if via == "id" and n[0] == "A" and key and canon(n[2]) and canon(n[2]) != canon(num):
                row["renumbered"] = "yes"
                outcome += "-renum"
        if internal:
            per[cid][("int", ctx)].append((site, elem, key, outcome, num, n[5] if i is not None else ""))
        else:
            per[cid][("ext", ctx)].append((site, ecid, tcid, elem, key, outcome, num, n[5] if i is not None else ""))
    return rows, per


# ---------------------------------------------------------------- emit

def emit(M, texts, checked, rows, per):
    for sub in ("D", "C", "Num"):
        os.makedirs(os.path.join(LIB, sub), exist_ok=True)
    etat = lambda e: "." + ETATS.get(e, "autre")
    B = lambda b: "true" if b else "false"

    # ---- which texts get a data module: the checked ones and everything they cite
    needed = set(checked)
    for cid in checked:
        for (kind, ctx), L in per[cid].items():
            if kind == "ext":
                needed.update(q[2] for q in L if q[2])
    data_ids = sorted(needed)

    # ---- article numbers that occur, in a node or in a tag: the kernel checks `n!` on each
    nums = set()
    for cid in data_ids:
        nums.update(n[2] for n in texts[cid].nodes if n[0] == "A" and n[2])
    for cid in checked:
        for (kind, ctx), L in per[cid].items():
            nums.update((q[4] if q[2] else "") if kind == "int" else (q[6] if q[4] else "") for q in L)
    nums = sorted(x for x in nums if canon(x))
    num_mods, n_enc_theorems = [], 0
    for k in range(0, len(nums), NUM_MODULE):
        mod = f"N{k // NUM_MODULE:03d}"
        part = nums[k:k + NUM_MODULE]
        out = [GEN, "import FrLaw.Basic", HDR, "namespace FrLaw.Num"]
        for c in range(0, len(part), NUM_CHUNK):
            pairs = ", ".join(f"({lean_str(s)}, n!{lean_str(s)})" for s in part[c:c + NUM_CHUNK])
            out.append(f"theorem enc_{mod}_{c // NUM_CHUNK} : encAll [{pairs}] = true := by decide +kernel")
            n_enc_theorems += 1
        out += ["end FrLaw.Num", ""]
        write_lean(os.path.join(LIB, "Num", mod + ".lean"), "\n".join(out))
        num_mods.append(mod)
    write_lean(os.path.join(LIB, "Num.lean"), "\n".join(
        [GEN, "-- For every article number that occurs: `n!\"...\"` is `enc \"...\"`, checked by the kernel."] +
        [f"import FrLaw.Num.{m}" for m in num_mods] + [""]))

    # ---- the index: the texts in force
    index_ids = sorted(enc_id(c) for c in M.in_force)
    out = [GEN, f"-- The {len(index_ids):,} texts in force on {M.date}, by identifier.", "import FrLaw.Basic", HDR,
           "namespace FrLaw"]
    emit_tree("index", "NSet", index_ids, lambda c: f"(nat_lit {c})", out, chunk=512)
    out += ["theorem index_sorted : index.sorted = true := by decide +kernel", "end FrLaw", ""]
    write_lean(os.path.join(LIB, "Index.lean"), "\n".join(out))

    # ---- data modules
    shards, cur, w = [], [], 0
    for cid in data_ids:
        t = texts[cid]
        n = len(t.nodes) + len(t.ids) + len(t.nums) + 20
        if cur and w + n > DATA_BUDGET:
            shards.append(cur)
            cur, w = [], 0
        cur.append(cid)
        w += n
    if cur:
        shards.append(cur)
    n_wf, n_wf_pieces = 0, 0
    for k, ids in enumerate(shards):
        mod = f"D{k:05d}"
        out, thms, small, small_w = [GEN, "import FrLaw.Basic", HDR, "namespace FrLaw.D", "open FrLaw"], [], [], 0

        def flush_small():
            nonlocal small, small_w, n_wf
            if small:
                thms.append(f"theorem wf_{mod}_{n_wf} : wfAll [{', '.join(small)}] = true := by decide +kernel")
                n_wf += 1
                small, small_w = [], 0

        for cid in ids:
            t = texts[cid]
            t.module, t.name = mod, "t_" + cid
            codes = t.codes

            def rn(n, codes=codes):
                p = codes[n[3]] if n[3] >= 0 else 0
                if n[0] == "S":
                    return f"(.section (nat_lit {n[1]}) {lean_str(n[2][:160])} (nat_lit {p}) {B(n[4])} {etat(n[5])})"
                return f"(.article (nat_lit {n[1]}) {num_term(n[2] if canon(n[2]) else '')} (nat_lit {p}) {B(n[4])} {etat(n[5])})"
            ix = sorted((e, codes[i]) for e, i in t.ids.items())
            kx = sorted((enc_num(s), t.nodes[i][2], codes[i]) for s, i in t.nums.items())
            ri = lambda p: f"(nat_lit {p[0]}) (nat_lit {p[1]})"
            rk = lambda p: f"{num_term(p[1])} (nat_lit {p[2]})"
            # titles can contain "/-" or "-/", which would open or close a Lean comment
            doc = (t.titrefull or t.titre or cid).replace("/-", "/ -").replace("-/", "- /")
            head = f"⟨nat_lit {t.ecid}, {lean_str(t.nature)}, {lean_str(t.titre or t.titrefull[:120])}, "
            if len(t.nodes) <= NODE_CHUNK and len(ix) <= IX_CHUNK:
                # a small text: one definition; checked with its neighbours in one `wfAll`
                out.append(f"/-- {doc} -/")
                out.append(f"noncomputable def {t.name} : Texte := {head}{inline_tree(t.nodes, rn)}, "
                           f"{inline_tree(ix, ri)}, {inline_tree(kx, rk)}⟩")
                if small and small_w + len(t.nodes) > WF_GROUP:
                    flush_small()
                small.append(t.name)
                small_w += len(t.nodes) + 5
            else:
                # a large text: its trees are cut into subtrees, each checked by one `decide`,
                # and `wf_<text>` puts them together
                sn = emit_tree(t.name + "_n", "Tree", t.nodes, rn, out, NODE_CHUNK)
                emit_tree(t.name + "_i", "Ix", ix, ri, out, IX_CHUNK)
                sx = emit_tree(t.name + "_k", "Ix", kx, rk, out, IX_CHUNK)
                out.append(f"/-- {doc} -/")
                out.append(f"noncomputable def {t.name} : Texte := {head}{t.name}_n, {t.name}_i, {t.name}_k⟩")
                for c in chunks_of(sn):
                    thms.append(f"theorem {c}_ok : {c}.all {t.name}.nodeOk = true := by decide +kernel")
                for c in chunks_of(sx):
                    thms.append(f"theorem {c}_ok : {c}.all {t.name}.numOk = true := by decide +kernel")
                n_wf_pieces += sum(1 for _ in chunks_of(sn)) + sum(1 for _ in chunks_of(sx))
                thms.append(f"theorem wf_{t.name} : {t.name}.wf = true := Texte.wf_of (by decide +kernel) (by decide +kernel) "
                            f"{glue(sn, 'Tree.all_node')} {glue(sx, 'Ix.all_node')}")
                n_wf += 1
        flush_small()
        out += thms + ["end FrLaw.D", ""]
        write_lean(os.path.join(LIB, "D", mod + ".lean"), "\n".join(out))

    # ---- check modules
    pairs = lambda xs: "[" + ", ".join("(" + ", ".join(str(x) for x in t) + ")" for t in xs) + "]"
    first = [c for c in SMOKE if c in per]
    cshards, cur, w = [], [], 0
    for cid in first + [c for c in checked if c not in first]:
        if first and cid not in first and cur and cur[-1][0] in first:
            cshards.append(cur)                         # the smoke texts end their module
            cur, w = [], 0
        for kind in ("int", "ext"):
            for ctx in CONTEXTS:
                L = per[cid].get((kind, ctx), [])
                for c in range(0, len(L), REF_CHUNK):
                    b = (cid, kind, ctx, c // REF_CHUNK, L[c:c + REF_CHUNK])    # (text, kind, context, chunk, refs)
                    n = len(b[4]) + 30
                    if cur and w + n > CHECK_BUDGET:
                        cshards.append(cur)
                        cur, w = [], 0
                    cur.append(b)
                    w += n
    if cur:
        cshards.append(cur)
    theorems = []                                       # (module, theorem, host, class, context, references, dangling, dead, stale, renumbered, absent)
    for k, bl in enumerate(cshards):
        mod = f"C{k:05d}"
        imps, out = {"FrLaw.Basic"}, []
        for cid, kind, ctx, cn, L in bl:
            t = texts[cid]
            imps.add("FrLaw.D." + t.module)
            base = f"c_{cid}_{kind}_{ctx}_{cn}"
            if kind == "int":
                refs = ", ".join(f"⟨nat_lit {q[0]}, nat_lit {q[1]}, {num_term(q[4] if q[2] else '')}⟩" for q in L)
                f1 = [(q[0], q[1]) for q in L if q[3] == "dangling"]
                f2 = [(q[0], q[1], etat(q[5])) for q in L if q[3].startswith("dead")]
                f3 = [(q[0], q[1]) for q in L if "-stale" in q[3]]
                f4 = [(q[0], q[1]) for q in L if "-renum" in q[3]]
                out.append(f"noncomputable def {base} : List Ref := [{refs}]")
                out.append(f"theorem {base}_ok : intCheck D.{t.name} {base} = ⟨{pairs(f1)}, {pairs(f2)}, {pairs(f3)}, {pairs(f4)}⟩ := by decide +kernel")
                theorems.append((mod, base + "_ok", cid, "internal", ctx, len(L), len(f1), len(f2), len(f3), len(f4), 0))
            else:
                imps.add("FrLaw.Index")
                for q in L:
                    if q[2]:
                        imps.add("FrLaw.D." + texts[q[2]].module)
                refs = ", ".join(f"⟨nat_lit {q[0]}, nat_lit {q[1]}, {'D.' + texts[q[2]].name if q[2] else 'Texte.absent'}, "
                                 f"nat_lit {q[3]}, {num_term(q[6] if q[4] else '')}⟩" for q in L)
                f0 = [(q[0], q[1]) for q in L if q[5] == "absent"]
                f1 = [(q[0], q[1], q[3]) for q in L if q[5] == "dangling"]
                f2 = [(q[0], q[1], q[3], etat(q[7])) for q in L if q[5].startswith("dead")]
                f3 = [(q[0], q[1], q[3]) for q in L if "-stale" in q[5]]
                f4 = [(q[0], q[1], q[3]) for q in L if "-renum" in q[5]]
                out.append(f"noncomputable def {base} : List ERef := [{refs}]")
                out.append(f"theorem {base}_ok : extCheck index {base} = ⟨{pairs(f0)}, {pairs(f1)}, {pairs(f2)}, {pairs(f3)}, {pairs(f4)}⟩ := by decide +kernel")
                theorems.append((mod, base + "_ok", cid, "external", ctx, len(L), len(f1), len(f2), len(f3), len(f4), len(f0)))
        text = [GEN] + [f"import {i}" for i in sorted(imps)] + [HDR, "namespace FrLaw.C", "open FrLaw"] + out + ["end FrLaw.C", ""]
        write_lean(os.path.join(LIB, "C", mod + ".lean"), "\n".join(text))

    write_lean(os.path.join(ROOT, "FrLaw.lean"), "\n".join(
        ["-- Generated by tools/generate.py. Root module: imports every generated module.",
         "import FrLaw.Basic", "import FrLaw.Num", "import FrLaw.Index"] +
        [f"import FrLaw.D.D{k:05d}" for k in range(len(shards))] +
        [f"import FrLaw.C.C{k:05d}" for k in range(len(cshards))] + [""]))
    for sub in ("D", "C", "Num"):                       # modules of an earlier run that no longer exist
        for f in glob.glob(os.path.join(LIB, sub, "*.lean")):
            if os.path.abspath(f) not in WRITTEN:
                os.remove(f)
    log(f"Lean: {len(num_mods)} number modules ({len(nums):,} numbers), {len(shards)} data modules "
        f"({len(data_ids):,} texts), {len(cshards)} check modules ({len(theorems):,} theorems)")
    return {"nums": len(nums), "num_modules": len(num_mods), "enc_theorems": n_enc_theorems,
            "data_modules": len(shards), "data_texts": len(data_ids), "check_modules": len(cshards),
            "wf_theorems": n_wf, "wf_pieces": n_wf_pieces, "theorems": theorems}


# ---------------------------------------------------------------- results

def write_results(M, texts, checked, rows, lean):
    os.makedirs(RES, exist_ok=True)
    C = collections.Counter((r["class"], r["ctx"], r["status"]) for r in rows)
    S = collections.Counter((r["class"], r["ctx"]) for r in rows if r["stale_id"] and r["class"] in ("internal", "external"))
    SR = collections.Counter((r["class"], r["ctx"]) for r in rows if r["stale_id"] and r["status"] in ("ok", "dead"))
    R = collections.Counter((r["class"], r["ctx"]) for r in rows if r["renumbered"])

    DG = collections.Counter()                          # what the dangling references are
    for r in rows:
        if r["status"] == "dangling":
            DG[(r["ctx"], "section" if r["target_id"][4:8] == "SCTA" else "former" if r["former_number_of"]
                else "never" if r["target_num"] else "nonum")] += 1

    IT = collections.Counter((r["ctx"], r["status"], r["in_text"]) for r in rows
                             if r["class"] in ("internal", "external") and r["in_text"])

    def cnt(cls=None, ctx=None, status=None):
        return sum(v for (c, x, s), v in C.items()
                   if (cls is None or c == cls) and (ctx is None or x == ctx) and (status is None or s == status))

    st = collections.Counter()
    for cid in checked:
        st.update(texts[cid].stats)
    natures = collections.Counter(texts[c].nature or "(none)" for c in checked)
    theorems = lean["theorems"]

    def ctx_block(ctx):
        return {
            "references": cnt(ctx=ctx),
            "checked_by_kernel": (cnt("internal", ctx) + cnt("external", ctx) - cnt("internal", ctx, "whole-text")
                                  - cnt(None, ctx, "not-in-build")),
            "internal": cnt("internal", ctx), "external": cnt("external", ctx),
            "internal_whole_text": cnt("internal", ctx, "whole-text"),
            "resolve_in_force": cnt("internal", ctx, "ok") + cnt("external", ctx, "ok"),
            "internal_dangling": cnt("internal", ctx, "dangling"),
            "external_dangling": cnt("external", ctx, "dangling"),
            "dangling": cnt("internal", ctx, "dangling") + cnt("external", ctx, "dangling"),
            "dangling_former_number": DG[(ctx, "former")],
            "dangling_number_never_borne": DG[(ctx, "never")],
            "dangling_no_number": DG[(ctx, "nonum")],
            "dangling_section": DG[(ctx, "section")],
            "internal_dead": cnt("internal", ctx, "dead"),
            "external_dead": cnt("external", ctx, "dead"),
            "dead": cnt("internal", ctx, "dead") + cnt("external", ctx, "dead"),
            "text_not_in_force": cnt("external", ctx, "text-not-in-force"),
            # the pattern finder: is the cited article number written in the citing text?
            "number_in_text": {st: {"looked_for": IT[(ctx, st, "yes")] + IT[(ctx, st, "no")], "found": IT[(ctx, st, "yes")]}
                               for st in ("ok", "dead", "dangling", "text-not-in-force")},
            "stale_id": S[("internal", ctx)] + S[("external", ctx)],
            "stale_id_found_by_number": SR[("internal", ctx)] + SR[("external", ctx)],
            "renumbered": R[("internal", ctx)] + R[("external", ctx)],
            "untargeted": cnt("untargeted", ctx), "other_collection": cnt("other-collection", ctx),
            "no_text": cnt("no-text", ctx), "not_in_build": cnt(None, ctx, "not-in-build"),
        }

    dead_by_etat = collections.Counter()
    for r in rows:
        if r["status"] == "dead" and r["ctx"] == "art":
            m = re.search(r"état ([A-Z_]+|non renseigné)", r["reason"])
            dead_by_etat[m.group(1) if m else "?"] += 1
    top = collections.Counter(r["target_cid"] for r in rows if r["status"] == "dead" and r["ctx"] == "art")
    top_dead = [{"cid": cid, "titre": (texts[cid].titre or texts[cid].titrefull).rstrip("."), "references": n}
                for cid, n in sorted(top.items(), key=lambda x: (-x[1], x[0]))[:8]]
    counts = {
        "date": M.date,
        "snapshot": M.snapshot,
        "source": "DILA, base LEGI (https://echanges.dila.gouv.fr/OPENDATA/LEGI/)",
        "archives": len(M.archives),
        "texts_known": len(M.versions),
        "texts_in_force": len(M.in_force),
        "texts_in_force_by_nature": dict(sorted(collections.Counter(
            v[1] or "(none)" for v in M.in_force.values()).items(), key=lambda x: -x[1])),
        "codes_in_force": sum(1 for v in M.in_force.values() if v[1] == "CODE"),
        "texts_checked": len(checked),
        "texts_checked_by_nature": dict(sorted(natures.items(), key=lambda x: -x[1])),
        "texts_data_only": lean["data_texts"] - len(checked),
        "articles_in_force": st["articles_live"],
        "articles_not_in_force": st["articles_dead"],
        "sections_in_force": st["sections_live"],
        "sections_not_in_force": st["sections_dead"],
        "nodes": st["articles_live"] + st["articles_dead"] + st["sections_live"] + st["sections_dead"],
        "identifiers_indexed": sum(len(texts[c].ids) for c in checked),
        "article_numbers_indexed": sum(len(texts[c].nums) for c in checked),
        "distinct_article_numbers": lean["nums"],
        "tagged_references_total": len(rows),
        "checked_by_kernel": sum(ctx_block(x)["checked_by_kernel"] for x in CONTEXTS),
        "in_articles": ctx_block("art"),
        "in_amending_articles": ctx_block("modif"),
        "in_visas": ctx_block("visas"),
        "dead_targets_in_articles_by_state": dict(sorted(dead_by_etat.items(), key=lambda x: -x[1])),
        "dead_targets_in_articles_by_text": top_dead,
        "not_checkable": {"untargeted": cnt("untargeted"), "other_collection": cnt("other-collection"),
                          "no_text": cnt("no-text")},
        "lean": {"number_modules": lean["num_modules"], "data_modules": lean["data_modules"],
                 "check_modules": lean["check_modules"], "reference_theorems": len(theorems),
                 "well_formed_theorems": lean["wf_theorems"], "well_formed_pieces": lean["wf_pieces"],
                 "encoding_theorems": lean["enc_theorems"], "index_theorems": 1,
                 "theorems": len(theorems) + lean["wf_theorems"] + lean["wf_pieces"] + lean["enc_theorems"] + 1},
        "data_notes": dict(sorted(M.notes.items())),
    }
    a = counts["in_articles"]
    counts["dangling_refs_total"] = a["dangling"]
    counts["dead_refs_total"] = a["dead"]
    counts["stale_ids_total"] = a["stale_id"]
    json.dump(counts, open(os.path.join(RES, "counts.json"), "w"), indent=2, ensure_ascii=False)
    json.dump({"date": M.date, "snapshot": M.snapshot, "source": "https://echanges.dila.gouv.fr/OPENDATA/LEGI/",
               "archives": M.archives}, open(os.path.join(RES, "snapshot.json"), "w"), indent=1)

    for r in rows:
        t = texts[r["host"]]
        r["host_title"] = t.titre or t.titrefull
        r["link"] = legifrance(r["host"], r["site_id"] if r["ctx"] != "visas" else None, t.nature == "CODE")
    fields = ["host", "host_title", "site", "site_id", "ctx", "class", "status", "reason", "label", "target_cid",
              "target_id", "target_num", "num_from_label", "in_text", "stale_id", "renumbered", "resolved_id",
              "resolved_num", "former_number_of", "link"]
    order = {"dangling": 0, "dead": 1, "text-not-in-force": 2}
    bad = [r for r in rows if r["status"] in order]
    bad.sort(key=lambda r: (CONTEXTS.index(r["ctx"]), order[r["status"]], r["host"], r["site_id"]))
    with gz_text(os.path.join(RES, "dangling-refs.csv.gz")) as f:
        wr = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(bad)
    with gz_text(os.path.join(RES, "all-tagged-refs.csv.gz")) as f:
        wr = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)
    with gz_text(os.path.join(RES, "theorems.csv.gz")) as f:
        wr = csv.writer(f)
        wr.writerow(["module", "theorem", "host", "class", "context", "references", "dangling", "dead", "stale",
                     "renumbered", "absent"])
        wr.writerows(theorems)
    write_md(bad, counts)
    return counts


def write_md(bad, counts):
    """Human-readable report: same numbers as counts.json."""
    n = lambda x: f"{x:,}"
    esc = lambda s: (s or "").replace("|", "\\|").replace("\n", " ")
    a = counts["in_articles"]
    md = ["# Dangling and dead tagged references", "",
          f"Generated by `tools/generate.py` from the LEGI database as it stands on {counts['date']}. "
          "Same numbers as [`counts.json`](counts.json).", "",
          f"**This page shows at most {n(MD_ROWS)} rows per section.** Every row is in "
          "[`dangling-refs.csv.gz`](dangling-refs.csv.gz) (gzipped CSV, one row per reference).", "",
          f"**Headline: {n(a['dangling'])} dangling references in the articles in force** "
          f"({n(a['internal_dangling'])} internal + {n(a['external_dangling'])} external): the cited text is in "
          "force, but nothing in it has the identifier of the tag or bears the article number it names. "
          f"A further **{n(a['dead'])} references in the articles in force** "
          f"({n(a['internal_dead'])} internal + {n(a['external_dead'])} external) resolve to an article or "
          "section of which no version is in force. Each is in a fault list proved by the Lean kernel "
          "(see `theorems.csv.gz`).", "",
          f"Not counted in either number: {n(a['text_not_in_force'])} references in the articles in force to a "
          "text that is itself no longer in force, and the references in amending articles and in visas.", "",
          "The last column is not the kernel's: a pattern finder looked for the cited article number in the "
          "words of the citing article (or of the visas). `yes`: the text itself cites the number. `no`: it "
          "was not found, so the citation is written in a way the pattern misses, or the tag is left over "
          "from an earlier version of the article. `-`: nothing to look for.", ""]
    classes = (("dangling", "Dangling: nothing has the identifier or bears the number"),
               ("dead", "Dead: the target exists, but no version of it is in force"),
               ("text-not-in-force", "The cited text is not in force (not dangling)"))
    for ctx, title in (("art", "In the articles in force"),
                       ("modif", "In amending articles in force (kept apart)"),
                       ("visas", "In the visas (the legal basis as it stood at signature; kept apart)")):
        md += [f"## {title}", ""]
        for status, sub in classes:
            sel = [r for r in bad if r["ctx"] == ctx and r["status"] == status]
            if not sel:
                continue
            ni = sum(1 for r in sel if r["class"] == "internal")
            head = f"### {sub}: {n(len(sel))}"
            if status != "text-not-in-force":
                head += f" ({n(ni)} internal + {n(len(sel) - ni)} external)"
            md += [head, ""]
            if len(sel) > MD_ROWS:
                md += [f"First {n(MD_ROWS)} of {n(len(sel))} rows; the rest are in the CSV.", ""]
            md += ["| Text | Site | Tag | Target | Why it fails | Number in the text? |", "|---|---|---|---|---|---|"]
            for r in sel[:MD_ROWS]:
                tgt = r["target_cid"] + (" " + r["target_id"] if r["target_id"] != r["target_cid"] else "")
                md.append(f"| [{esc(r['host_title'])[:60]}]({r['link']}) ({r['host']}) | {esc(r['site'])} | "
                          f"{esc(r['label'])[:90]} | {esc(tgt)} | {esc(r['reason'])} | {r['in_text'] or '-'} |")
            md.append("")
    open(os.path.join(RES, "dangling-refs.md"), "w").write("\n".join(md))


# ---------------------------------------------------------------- self-check

def self_check(t):
    """The conditions of `Texte.wf`, computed here. A failure is a bug in this file; the Lean
    kernel checks the same conditions again on the generated data."""
    for i, n in enumerate(t.nodes):
        j = t.ids.get(n[1])
        assert j is not None and t.nodes[j][1] == n[1], (t.cid, "own id not indexed", n)
        if n[0] == "A" and canon(n[2]):
            j = t.nums.get(canon(n[2]))
            assert j is not None, (t.cid, "number not indexed", n)
            assert not n[4] or t.nodes[j][4], (t.cid, "number leads to a dead article although one is in force", n)
    for s, i in t.nums.items():
        assert t.nodes[i][0] == "A" and canon(t.nodes[i][2]) == s, (t.cid, "number index entry wrong", s)
    assert all(e > 0 for e in t.ids), (t.cid, "non-positive id")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="snapshot date (default: the day after the last archive)")
    ap.add_argument("--check", nargs="*", default=[], help="only these texts get check modules (CIDs)")
    a = ap.parse_args()
    M = Model(a.date)
    M.load_texts()
    checked = sorted(M.in_force)
    if a.check:
        missing = [c for c in a.check if c not in M.in_force]
        if missing:
            sys.exit(f"not in force on {M.date}: {missing}")
        checked = sorted(a.check)
    # every text in force is built: any of them can be cited
    M.load_structure(set(M.in_force))
    texts = {}
    for i, cid in enumerate(sorted(M.in_force)):
        texts[cid] = t = M.build(cid)
        self_check(t)
        if (i + 1) % 20000 == 0:
            log(f"built {i + 1:,} texts")
    M.kids.clear()
    log(f"built {len(texts):,} texts: {sum(len(t.nodes) for t in texts.values()):,} nodes, "
        f"{sum(len(t.ids) for t in texts.values()):,} identifiers")
    rows, per = classify(M, texts, checked)
    log(f"{len(rows):,} tagged references")
    lean = emit(M, texts, checked, rows, per)
    counts = write_results(M, texts, checked, rows, lean)
    shown = {k: v for k, v in counts.items() if k not in ("texts_checked_by_nature",)}
    print(json.dumps(shown, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
