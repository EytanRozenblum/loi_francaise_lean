#!/bin/sh
# Build and kernel-check everything: `lake build` elaborates every generated module, and every
# `by decide +kernel` theorem is checked by the Lean kernel. The log goes to logs/build-full.log,
# followed by the measurements that tools/build_stats.py reads.
#
# LEAN_NUM_THREADS bounds Lake's job pool (Lake 5 has no -j). Allow 2 GB of RAM per job: the
# default of 4 jobs suits a 16 GB machine.
#
# Usage: sh tools/build.sh [lake build targets...]
cd "$(dirname "$0")/.." || exit 1
if [ -x .elan/bin/lake ]; then            # a toolchain installed inside the project
  ELAN_HOME="$PWD/.elan"; PATH="$PWD/.elan/bin:$PATH"; export ELAN_HOME
else
  PATH="$HOME/.elan/bin:$PATH"
fi
export PATH
export LEAN_NUM_THREADS="${LEAN_NUM_THREADS:-4}"
mkdir -p logs
echo "lake build $* with LEAN_NUM_THREADS=$LEAN_NUM_THREADS (log: logs/build-full.log)"
# Python runs lake so that the exit status, the wall clock and the peak memory of the largest
# Lean process are measured the same way on macOS and Linux.
python3 -I - "$@" > logs/build-full.log 2>&1 <<'EOF'
import os, resource, subprocess, sys, time
t0 = time.time()
rc = subprocess.call(["lake", "build"] + sys.argv[1:])
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
peak_kb = ru.ru_maxrss // 1024 if sys.platform == "darwin" else ru.ru_maxrss   # macOS counts bytes
sys.stdout.flush()
print(f"build-sh: exit {rc}")
print(f"build-sh: seconds {round(time.time() - t0)}")
print(f"build-sh: cpu_seconds {round(ru.ru_utime + ru.ru_stime)}")
print(f"build-sh: peak_rss_kb {peak_kb}")
print(f"build-sh: threads {os.environ['LEAN_NUM_THREADS']}")
sys.exit(rc)
EOF
rc=$?
grep -E "error|Build completed|build-sh:" logs/build-full.log | tail -8
exit $rc
