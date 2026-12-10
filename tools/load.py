#!/usr/bin/env python3
"""Read the LEGI archives into one SQLite file: .cache/legi.sqlite.

  python3 -I tools/load.py [--workers 6] [--fresh]

Reads the archives listed in .cache/legi/manifest.json (written by tools/fetch.py) in order:
the global dump first, then every daily increment. Nothing is unpacked to disk: the tar
stream is read once and each XML file is parsed in memory. The global dump takes about
a quarter of an hour; the increments a few seconds each. A later run only reads the archives
that were added to the manifest since (`--fresh` starts over).

An increment holds the files that changed, plus two lists of what was removed:
`liste_suppression_legi.dat` (one document per line) and `liste_suppression_legi_dossier.dat`
(a whole text directory per line). For each increment the removals are applied first, then
its files replace any older copy of the same document.

A document is identified the way the archive identifies it, by its place in the tree:
(dossier, text directory, document id), where dossier is one of code_en_vigueur,
TNC_en_vigueur, code_non_vigueur, TNC_non_vigueur.

What is kept:
  textes     one row per `texte/version` file: nature, title, state, dates
  articles   one row per article version: number, state, dates, type, the ids of its versions
  sections   one row per section version: its heading
  enfants    the ordered children of each text version (`texte/struct`) and of each section
  liens      the tagged links of each article and each text for which it is the source
             (`sens="source"`); the others are only counted, in the column `vus`
  contenus   the words of each article version, and the visas of each text version, that LEGI
             marks as in force (zlib-compressed plain text). They never reach Lean: they are
             only used to see whether a cited article number can be read in the citing text.
"""
import argparse, json, multiprocessing, os, re, sqlite3, tarfile, time, zlib
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
DB = os.path.join(CACHE, "legi.sqlite")

SCHEMA = """
CREATE TABLE textes (dossier TEXT, cid TEXT, id TEXT, nature TEXT, num TEXT, nor TEXT, titre TEXT,
  titrefull TEXT, etat TEXT, debut TEXT, fin TEXT, date_texte TEXT, date_publi TEXT, modif TEXT,
  visas INTEGER, vus TEXT, seq INTEGER, PRIMARY KEY (dossier, cid, id)) WITHOUT ROWID;
CREATE TABLE articles (dossier TEXT, cid TEXT, id TEXT, num TEXT, etat TEXT, debut TEXT, fin TEXT,
  type TEXT, ctx_cid TEXT, versions TEXT, vus TEXT, seq INTEGER,
  PRIMARY KEY (dossier, cid, id)) WITHOUT ROWID;
CREATE TABLE sections (dossier TEXT, cid TEXT, id TEXT, titre TEXT, ctx_cid TEXT, seq INTEGER,
  PRIMARY KEY (dossier, cid, id)) WITHOUT ROWID;
CREATE TABLE enfants (dossier TEXT, cid TEXT, parent TEXT, pos INTEGER, kind TEXT, id TEXT,
  chain TEXT, debut TEXT, fin TEXT, etat TEXT, num TEXT, niv INTEGER, titre TEXT,
  PRIMARY KEY (dossier, cid, parent, pos)) WITHOUT ROWID;
CREATE TABLE liens (dossier TEXT, cid TEXT, src TEXT, pos INTEGER, typelien TEXT, sens TEXT,
  cidtexte TEXT, id TEXT, num TEXT, naturetexte TEXT, numtexte TEXT, nortexte TEXT, datesigna TEXT,
  label TEXT, PRIMARY KEY (dossier, cid, src, pos)) WITHOUT ROWID;
CREATE TABLE contenus (dossier TEXT, cid TEXT, id TEXT, texte BLOB,
  PRIMARY KEY (dossier, cid, id)) WITHOUT ROWID;
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
"""
# created once the global dump is in: filling an indexed table is much slower
INDEXES = """
CREATE INDEX IF NOT EXISTS articles_id ON articles (id);
CREATE INDEX IF NOT EXISTS textes_cid ON textes (cid);
CREATE INDEX IF NOT EXISTS textes_id ON textes (id);
CREATE INDEX IF NOT EXISTS sections_id ON sections (id);
CREATE INDEX IF NOT EXISTS enfants_id ON enfants (id);
"""
KEEP_TEXT = ("VIGUEUR", "ABROGE_DIFF")

# Path of a document inside an archive:
#   [<stamp>/]legi/global/code_et_TNC_<en|non>_vigueur/<dossier>/<LEGI|JORF>/TEXT/../<text dir>/
#       texte/version/<id>.xml | texte/struct/<id>.xml | section_ta/../<id>.xml | article/../<id>.xml
PATH_RE = re.compile(r"legi/global/code_et_TNC_(?:en|non)_vigueur/((?:code|TNC)_(?:en|non)_vigueur)/"
                     r"(?:[A-Z]+/)+(?:\d\d/)+([A-Z]{8}\d{12})(?:/(.*))?$")


def split_path(p):
    """-> (dossier, text dir, kind, doc id) or None. kind: V version, S struct, T section, A article,
    '' for the text directory itself."""
    m = PATH_RE.search(p[:-4] if p.endswith(".xml") else p)
    if not m:
        return None
    dossier, cid, rest = m.groups()
    if not rest:
        return dossier, cid, "", ""
    doc = rest.rsplit("/", 1)[-1]
    if rest.startswith("texte/version/"):
        return dossier, cid, "V", doc
    if rest.startswith("texte/struct/"):
        return dossier, cid, "S", doc
    if rest.startswith("section_ta/"):
        return dossier, cid, "T", doc
    if rest.startswith("article/"):
        return dossier, cid, "A", doc
    return None


def squash(s):
    return " ".join((s or "").split())


def links(parent):
    """Every LIEN under `parent` -> (rows kept: the document is the source, counts of all as text)."""
    kept, seen = [], {}
    if parent is None:
        return kept, ""
    for i, l in enumerate(parent.iter("LIEN")):
        g = l.get
        key = (g("typelien") or "?") + "/" + (g("sens") or "?")
        seen[key] = seen.get(key, 0) + 1
        if g("sens") == "source":
            kept.append((i, g("typelien") or "", "source", g("cidtexte") or "", g("id") or "", squash(g("num")),
                         g("naturetexte") or "", g("numtexte") or "", g("nortexte") or "",
                         g("datesignatexte") or "", squash("".join(l.itertext()))[:200]))
    return kept, " ".join(f"{k}={n}" for k, n in sorted(seen.items()))


def children(parent):
    out = []
    if parent is None:
        return out
    for pos, c in enumerate(parent):
        g = c.get
        if c.tag == "LIEN_ART":
            out.append((pos, "A", g("id") or "", "", g("debut") or "", g("fin") or "", g("etat") or "",
                        squash(g("num")), 0, ""))
        elif c.tag == "LIEN_SECTION_TA":
            out.append((pos, "S", g("id") or "", g("cid") or "", g("debut") or "", g("fin") or "",
                        g("etat") or "", "", int(g("niv") or 0), squash("".join(c.itertext()))[:300]))
    return out


def words(e):
    """The plain text under an element, compressed; None if there is none."""
    if e is None:
        return None
    t = squash(" ".join(e.itertext()))
    return zlib.compress(t.encode("utf-8"), 6) if t else None


def parse(job):
    """(kind, bytes) -> (kind, row, child rows, link rows, text) or an error string."""
    kind, data = job
    try:
        root = ET.fromstring(data)
    except ET.ParseError as ex:
        return f"XML error: {ex}"
    ft = root.findtext
    if kind == "A":
        a = "META/META_SPEC/META_ARTICLE/"
        ctx = root.find("CONTEXTE/TEXTE")
        vers = " ".join(v.get("id") or "" for v in root.iterfind("VERSIONS/VERSION/LIEN_ART"))
        kept, seen = links(root.find("LIENS"))
        row = (squash(ft(a + "NUM")), ft(a + "ETAT") or "", ft(a + "DATE_DEBUT") or "", ft(a + "DATE_FIN") or "",
               ft(a + "TYPE") or "", (ctx.get("cid") or "") if ctx is not None else "", vers, seen)
        return kind, row, [], kept, words(root.find("BLOC_TEXTUEL/CONTENU")) if row[1] in KEEP_TEXT else None
    if kind == "V":
        c, v = "META/META_SPEC/META_TEXTE_CHRONICLE/", "META/META_SPEC/META_TEXTE_VERSION/"
        kept, seen = links(root.find(v + "LIENS"))
        visas = root.find("VISAS/CONTENU")
        has_visas = int(visas is not None and bool(squash("".join(visas.itertext()))))
        row = (ft("META/META_COMMUN/NATURE") or "", squash(ft(c + "NUM")), ft(c + "NOR") or "",
               squash(ft(v + "TITRE")), squash(ft(v + "TITREFULL")), ft(v + "ETAT") or "",
               ft(v + "DATE_DEBUT") or "", ft(v + "DATE_FIN") or "", ft(c + "DATE_TEXTE") or "",
               ft(c + "DATE_PUBLI") or "", ft(c + "DERNIERE_MODIFICATION") or "", has_visas, seen)
        return kind, row, [], kept, words(visas) if row[5] in KEEP_TEXT else None
    if kind == "S":
        return kind, (), children(root.find("STRUCT")), [], None
    if kind == "T":
        ctx = root.find("CONTEXTE/TEXTE")
        row = (squash(ft("TITRE_TA"))[:300], (ctx.get("cid") or "") if ctx is not None else "")
        return kind, row, children(root.find("STRUCTURE_TA")), [], None
    return "unknown kind"


class Store:
    def __init__(self, db):
        self.db, self.n = db, 0

    def remove(self, dossier, cid, kind, doc):
        d, key = self.db, (dossier, cid, doc)
        if kind == "A":
            d.execute("DELETE FROM articles WHERE dossier=? AND cid=? AND id=?", key)
            d.execute("DELETE FROM liens WHERE dossier=? AND cid=? AND src=?", key)
            d.execute("DELETE FROM contenus WHERE dossier=? AND cid=? AND id=?", key)
        elif kind == "V":
            d.execute("DELETE FROM textes WHERE dossier=? AND cid=? AND id=?", key)
            d.execute("DELETE FROM liens WHERE dossier=? AND cid=? AND src=?", key)
            d.execute("DELETE FROM contenus WHERE dossier=? AND cid=? AND id=?", key)
        elif kind == "S":
            d.execute("DELETE FROM enfants WHERE dossier=? AND cid=? AND parent=?", key)
        elif kind == "T":
            d.execute("DELETE FROM sections WHERE dossier=? AND cid=? AND id=?", key)
            d.execute("DELETE FROM enfants WHERE dossier=? AND cid=? AND parent=?", key)

    def remove_dir(self, dossier, cid):
        for t in ("textes", "articles", "sections", "enfants", "liens", "contenus"):
            self.db.execute(f"DELETE FROM {t} WHERE dossier=? AND cid=?", (dossier, cid))

    def put(self, where, parsed, seq, replace):
        dossier, cid, kind, doc = where
        kind, row, kids, kept, text = parsed
        d, key = self.db, (dossier, cid, doc)
        if replace:
            self.remove(dossier, cid, kind, doc)
        if kind == "A":
            d.execute("INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", key + row + (seq,))
        elif kind == "V":
            d.execute("INSERT INTO textes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", key + row + (seq,))
        elif kind == "T":
            d.execute("INSERT INTO sections VALUES (?,?,?,?,?,?)", key + row + (seq,))
        if kids:
            d.executemany("INSERT INTO enfants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [key + k for k in kids])
        if kept:
            d.executemany("INSERT INTO liens VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [key + k for k in kept])
        if text:
            d.execute("INSERT INTO contenus VALUES (?,?,?,?)", key + (text,))
        self.n += 1


def members(path):
    """Yield (name, bytes) for every regular file of a .tar.gz, read as a stream."""
    with tarfile.open(path, "r|gz") as tf:
        for m in tf:
            if m.isfile():
                yield m.name, tf.extractfile(m).read()


def load_archive(path, seq, store, pool, first):
    """`first`: the global dump on an empty database, so there is nothing to replace or remove."""
    t0, removed, removed_dirs, errors, skipped, n0 = time.time(), [], [], [], 0, store.n
    pending = []                                   # (where, job) waiting for the pool

    def flush():
        jobs = [j for _, j in pending]
        results = pool.map(parse, jobs, chunksize=256) if pool else map(parse, jobs)
        for (where, _), res in zip(pending, results):
            if isinstance(res, str):
                errors.append((where, res))
            else:
                store.put(where, res, seq, not first)
        pending.clear()

    def files():
        """The XML documents of the archive. For an increment the whole archive is read first,
        so that both removal lists are known before any document is stored."""
        if first:
            yield from members(path)
            return
        every = list(members(path))
        for name, data in every:
            if name.endswith("liste_suppression_legi.dat"):
                removed.extend(data.decode("utf-8", "replace").split())
            elif name.endswith("liste_suppression_legi_dossier.dat"):
                removed_dirs.extend(l.split()[0] for l in data.decode("utf-8", "replace").splitlines() if l.strip())
        for p in removed_dirs:
            w = split_path(p)
            if w and not w[2]:
                store.remove_dir(w[0], w[1])
        for p in removed:
            w = split_path(p)
            if w and w[2]:
                store.remove(*w)
        yield from every

    for name, data in files():
        if not name.endswith(".xml"):
            continue
        where = split_path(name)
        if not where or not where[2]:
            skipped += 1
            continue
        pending.append((where, (where[2], data)))
        if len(pending) >= 20000:
            flush()
            if (store.n - n0) % 200000 < 20000:
                print(f"    {store.n - n0:,} documents, {time.time() - t0:.0f} s", flush=True)
    flush()
    print(f"  [{seq}] {os.path.basename(path)}: {store.n - n0:,} documents, "
          f"{len(removed):,} + {len(removed_dirs):,} directories removed, "
          f"{len(errors)} unreadable, {skipped} other files, {time.time() - t0:.0f} s", flush=True)
    return errors


def main():
    global DB
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--fresh", action="store_true", help="rebuild from the global dump")
    ap.add_argument("--only", type=int, help="read only the first N archives (for tests)")
    ap.add_argument("--out", default=DB, help="the SQLite file to write (default .cache/legi.sqlite)")
    a = ap.parse_args()
    DB = a.out
    manifest = json.load(open(os.path.join(CACHE, "legi", "manifest.json")))
    archives = manifest["archives"][: a.only] if a.only else manifest["archives"]
    sig = lambda xs: [(x["name"], x["sha256"]) for x in xs]
    done, unreadable = [], []
    if os.path.exists(DB) and not a.fresh:
        db = sqlite3.connect(DB)
        try:
            done = json.loads(db.execute("SELECT v FROM meta WHERE k='archives'").fetchone()[0])
            unreadable = json.loads(db.execute("SELECT v FROM meta WHERE k='unreadable'").fetchone()[0])
        except (sqlite3.Error, TypeError):
            done = []
        if not done or sig(done) != sig(archives)[: len(done)]:
            db.close()
            done = []                               # another dump, or not ours: start over
    if not done:
        for suffix in ("", "-journal", "-wal", "-shm"):
            if os.path.exists(DB + suffix):
                os.remove(DB + suffix)
        db = sqlite3.connect(DB)
        db.executescript(SCHEMA)
        unreadable = []
    if len(done) == len(archives):
        print(f"{DB} is up to date ({len(done)} archives, snapshot {done[-1]['stamp']})")
        return
    db.executescript("PRAGMA journal_mode=MEMORY; PRAGMA synchronous=OFF; PRAGMA cache_size=-2000000;")
    store = Store(db)
    pool = multiprocessing.Pool(a.workers) if a.workers > 1 else None
    for seq in range(len(done), len(archives)):
        arc = archives[seq]
        errors = load_archive(os.path.join(CACHE, "legi", arc["name"]), seq, store, pool, seq == 0)
        unreadable += [list(w) + [e] for w, e in errors]
        # one transaction per archive: an interrupted run resumes after the last complete one
        db.execute("INSERT OR REPLACE INTO meta VALUES ('archives', ?)", (json.dumps(archives[: seq + 1]),))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('snapshot', ?)", (arc["stamp"],))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('unreadable', ?)", (json.dumps(unreadable),))
        db.commit()
        if seq == 0:
            db.executescript(INDEXES)
    if pool:
        pool.close()
    db.execute("ANALYZE")
    db.commit()
    db.executescript(INDEXES)
    for t in ("textes", "articles", "sections", "enfants", "liens", "contenus"):
        print(f"  {t}: {db.execute(f'SELECT count(*) FROM {t}').fetchone()[0]:,}")
    db.close()
    print(f"wrote {DB} ({os.path.getsize(DB) / 1e9:.2f} GB), {len(archives)} archives, "
          f"snapshot {archives[-1]['stamp']}, {len(unreadable)} unreadable documents")


if __name__ == "__main__":
    main()
