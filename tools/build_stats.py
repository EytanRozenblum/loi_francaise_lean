#!/usr/bin/env python3
"""Record a finished build's measurements in results/build.json, for the README.

  python3 -I tools/build_stats.py [logs/build-full.log]

Reads the lines tools/build.sh appends to the lake output. If logs/audit.log holds the output of
tools/audit_axioms.lean, its result is recorded too.
"""
import json, os, platform, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "logs", "build-full.log")).read()


def field(name):
    m = re.search(rf"^build-sh: {name} (\d+)$", log, re.M)
    if not m:
        sys.exit(f"no 'build-sh: {name}' in the log: was the build run through tools/build.sh?")
    return int(m.group(1))


secs = field("seconds")
built = len(re.findall(r"Built FrLaw", log))
if not re.search(r"^Build completed successfully", log, re.M) or field("exit") != 0:
    sys.exit("the log does not end in a successful build")
if built == 0:
    sys.exit("nothing was built (an up-to-date tree?): measure a clean build, after `rm -rf .lake/build`")
try:
    mem_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30)
except (ValueError, OSError):
    mem_gb = 0
stats = {
    "exit_status": 0,
    "wall_clock_seconds": secs,
    "wall_clock": (f"{secs // 3600} h {secs % 3600 // 60} min" if secs >= 3600 else f"{round(secs / 60)} min"),
    "cpu_seconds": field("cpu_seconds"),
    "peak_rss_per_process_mb": round(field("peak_rss_kb") / 1024),
    "modules_built": built,
    "lean_num_threads": field("threads"),
    "machine": f"{os.cpu_count()} cores and {mem_gb} GB of RAM ({platform.system()}, {platform.machine()})",
    "lean_toolchain": open(os.path.join(ROOT, "lean-toolchain")).read().strip(),
}
# the axiom audit, if it was run: lake env lean tools/audit_axioms.lean > logs/audit.log 2>&1
audit = os.path.join(ROOT, "logs", "audit.log")
if os.path.exists(audit):
    m = re.search(r"(\d+) theorems under `FrLaw` \((\d+) declarations in all\); axioms the theorems depend on: \[(.*?)\]",
                  open(audit).read())
    if m:
        stats["axiom_audit"] = {"theorems": int(m.group(1)), "declarations": int(m.group(2)),
                                "axioms": [x.strip() for x in m.group(3).split(",") if x.strip()]}
json.dump(stats, open(os.path.join(ROOT, "results", "build.json"), "w"), indent=2)
print(json.dumps(stats, indent=1))
