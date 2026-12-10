#!/usr/bin/env python3
"""Download the LEGI open data archives published by the DILA into .cache/legi/.

  python3 -I tools/fetch.py list                      what the server offers right now
  python3 -I tools/fetch.py get [--until STAMP]       the global dump + every later increment
                                [--connections 4]

LEGI ("Codes, lois et règlements consolidés") is published at
https://echanges.dila.gouv.fr/OPENDATA/LEGI/ as one full dump
(`Freemium_legi_global_<stamp>.tar.gz`, about 1.2 GB) and one small increment per day
(`LEGI_<stamp>.tar.gz`). The server only keeps the latest dump and the increments after it.

`get` downloads the newest dump and every increment whose stamp is later than the dump's
(and not later than `--until`, format YYYYMMDD-HHMMSS, if given). Nothing is fetched twice:
a file that is already complete is skipped, and an interrupted download resumes where it
stopped. Large files are fetched in 64 MiB segments over a few connections, because the
server serves about 0.4 MB/s per connection.

Afterwards `.cache/legi/manifest.json` lists every archive with its size and SHA-256.
tools/generate.py reads the archives in that order.

Set LFL_CONTACT to put a contact address in the User-Agent.
"""
import argparse, hashlib, json, os, queue, re, ssl, sys, threading, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(ROOT, ".cache", "legi")
BASE = "https://echanges.dila.gouv.fr/OPENDATA/LEGI/"
SEG = 64 * 1024 * 1024
UA = "loi-francaise-lean/0.1 (open data LEGI; research)" + (
    " contact: " + os.environ["LFL_CONTACT"] if os.environ.get("LFL_CONTACT") else "")
GLOBAL_RE = re.compile(r"^Freemium_legi_global_(\d{8}-\d{6})\.tar\.gz$")
INCR_RE = re.compile(r"^LEGI_(\d{8}-\d{6})\.tar\.gz$")


def tls_context():
    """Certificates are always verified. The python.org builds for macOS ship without any CA
    certificate, so when Python's own store is empty the system bundle is loaded instead."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats()["x509_ca"]:
        for bundle in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
            if os.path.exists(bundle):
                ctx.load_verify_locations(bundle)
                break
    return ctx


TLS = tls_context()


def open_url(url, headers=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout, context=TLS)


def listing():
    """-> [(name, stamp, kind)] for every archive on the server, in stamp order."""
    html = open_url(BASE).read().decode("utf-8", "replace")
    out = []
    for name in sorted(set(re.findall(r'href="([^"?/]+\.tar\.gz)"', html))):
        for kind, rx in (("global", GLOBAL_RE), ("increment", INCR_RE)):
            m = rx.match(name)
            if m:
                out.append((name, m.group(1), kind))
    return sorted(out, key=lambda x: x[1])


def select(entries, until=None):
    """The newest global dump and the increments after it (up to `until`)."""
    globs = [e for e in entries if e[2] == "global" and (until is None or e[1] <= until)]
    if not globs:
        sys.exit("no global dump on the server (or none before --until)")
    g = globs[-1]
    incs = [e for e in entries if e[2] == "increment" and e[1] > g[1] and (until is None or e[1] <= until)]
    return [g] + incs


def remote_size(url):
    for attempt in range(6):
        try:
            with open_url(url, {"Range": "bytes=0-0"}) as r:
                cr = r.headers.get("Content-Range", "")
                m = re.search(r"/(\d+)$", cr)
                if m:
                    return int(m.group(1)), r.headers.get("Last-Modified", "")
                return int(r.headers["Content-Length"]), r.headers.get("Last-Modified", "")
        except (urllib.error.URLError, OSError, KeyError) as ex:
            time.sleep(2 + 3 * attempt)
            last = ex
    sys.exit(f"cannot get the size of {url}: {last}")


class Progress:
    def __init__(self, total, done):
        self.total, self.done, self.lock = total, done, threading.Lock()
        self.t0, self.d0, self.last = time.time(), done, 0.0

    def add(self, n):
        with self.lock:
            self.done += n
            now = time.time()
            if now - self.last >= 15:
                self.last = now
                rate = (self.done - self.d0) / max(now - self.t0, 1e-9)
                eta = (self.total - self.done) / rate if rate > 0 else 0
                print(f"    {self.done / 1e6:8.1f} / {self.total / 1e6:.1f} MB  "
                      f"{rate / 1e6:.2f} MB/s  eta {eta / 60:.0f} min", flush=True)


def fetch_segment(url, path, start, length, prog):
    """Fill `path` up to `length` bytes with bytes [start, start+length) of `url`; resumable."""
    attempt = 0
    while True:
        have = os.path.getsize(path) if os.path.exists(path) else 0
        if have >= length:
            return
        try:
            rng = f"bytes={start + have}-{start + length - 1}"
            with open_url(url, {"Range": rng}) as r, open(path, "ab") as f:
                if r.status != 206:
                    raise OSError(f"server ignored the Range header (status {r.status})")
                while True:
                    buf = r.read(1 << 16)
                    if not buf:
                        break
                    f.write(buf)
                    prog.add(len(buf))
            attempt = 0
        except (urllib.error.URLError, OSError) as ex:
            attempt += 1
            if attempt > 30:
                raise
            time.sleep(min(60, 2 * attempt))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()


def download(name, connections):
    """-> (size, last_modified). Leaves the complete file at DEST/name."""
    url, final = BASE + name, os.path.join(DEST, name)
    size, modified = remote_size(url)
    if os.path.exists(final) and os.path.getsize(final) == size:
        return size, modified
    segdir = final + ".seg"
    os.makedirs(segdir, exist_ok=True)
    if os.path.exists(final):                       # an interrupted plain download: keep its head
        head = os.path.getsize(final)
        if head < min(SEG, size) and not os.path.exists(os.path.join(segdir, "00000")):
            os.replace(final, os.path.join(segdir, "00000"))
        else:
            os.remove(final)
    segs = [(k, k * SEG, min(SEG, size - k * SEG)) for k in range((size + SEG - 1) // SEG)]
    part = lambda k: os.path.join(segdir, f"{k:05d}")
    done = sum(min(os.path.getsize(part(k)), n) for k, _, n in segs if os.path.exists(part(k)))
    print(f"  {name}: {size / 1e6:.1f} MB, {len(segs)} segment(s), {done / 1e6:.1f} MB already here", flush=True)
    prog, q, errors = Progress(size, done), queue.Queue(), []
    for s in segs:
        q.put(s)

    def worker():
        while True:
            try:
                k, start, n = q.get_nowait()
            except queue.Empty:
                return
            try:
                fetch_segment(url, part(k), start, n, prog)
            except Exception as ex:                 # reported after the other threads finish
                errors.append(f"segment {k}: {ex}")

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(connections, len(segs)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        sys.exit(f"{name}: download failed, rerun to resume\n  " + "\n  ".join(errors))
    with open(final + ".tmp", "wb") as out:
        for k, _, n in segs:
            if os.path.getsize(part(k)) != n:
                sys.exit(f"{name}: segment {k} has the wrong size, rerun to resume")
            with open(part(k), "rb") as f:
                for buf in iter(lambda: f.read(1 << 20), b""):
                    out.write(buf)
    if os.path.getsize(final + ".tmp") != size:
        sys.exit(f"{name}: assembled size differs from the server's")
    os.replace(final + ".tmp", final)
    for k, _, _ in segs:
        os.remove(part(k))
    os.rmdir(segdir)
    return size, modified


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["list", "get"])
    ap.add_argument("--until", help="ignore archives later than this stamp (YYYYMMDD-HHMMSS)")
    ap.add_argument("--connections", type=int, default=4)
    a = ap.parse_args()
    entries = listing()
    chosen = select(entries, a.until)
    if a.cmd == "list":
        for name, stamp, kind in entries:
            print(("* " if (name, stamp, kind) in chosen else "  ") + f"{kind:9} {name}")
        print(f"{len(chosen)} archive(s) selected (*): 1 global dump + {len(chosen) - 1} increments")
        return
    os.makedirs(DEST, exist_ok=True)
    mpath = os.path.join(DEST, "manifest.json")
    old = {}
    if os.path.exists(mpath):
        old = {x["name"]: x for x in json.load(open(mpath))["archives"]}
    archives = []
    for i, (name, stamp, kind) in enumerate(chosen):
        size, modified = download(name, a.connections)
        prev = old.get(name)
        digest = prev["sha256"] if prev and prev["size"] == size else sha256(os.path.join(DEST, name))
        archives.append({"name": name, "stamp": stamp, "kind": kind, "size": size,
                         "last_modified": modified, "sha256": digest})
        print(f"[{i + 1}/{len(chosen)}] {name}  {size:,} bytes  sha256 {digest[:16]}...", flush=True)
        json.dump({"source": BASE, "archives": archives}, open(mpath + ".tmp", "w"), indent=1)
        os.replace(mpath + ".tmp", mpath)
        time.sleep(1)                               # be polite between files
    print(f"done: {len(archives)} archives, {sum(x['size'] for x in archives) / 1e9:.2f} GB, "
          f"snapshot stamp {archives[-1]['stamp']}")


if __name__ == "__main__":
    main()
