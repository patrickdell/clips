#!/bin/bash
# Every test, in parallel: unit tests, web page, magazine layout, browser extension. Run from Git Bash. Pictures land in $1 (optional).
cd "$(dirname "$0")/.." || exit 1
out=${1:-$(mktemp -d)}; mkdir -p "$out"; w=$(cygpath -m "$out" 2>/dev/null || echo "$out")
export MSYS_NO_PATHCONV=1
docker build -q --target test -t clips-test . >/dev/null & a=$!
docker build -q -f e2e/Dockerfile -t clips-e2e . >/dev/null & b=$!
wait $a && wait $b || { echo "build failed"; exit 1; }
timeout 75 docker run --rm --init clips-test >"$out/unit.log" 2>&1 & p1=$!
timeout 75 docker run --rm --init --shm-size 512m -v "$w:/out" -e TEST=test_page.py clips-e2e >"$out/page.log" 2>&1 & p2=$!
timeout 75 docker run --rm --init --shm-size 512m -v "$w:/out" -e TEST=test_extension.py clips-e2e >"$out/extension.log" 2>&1 & p3=$!
timeout 75 docker run --rm --init --shm-size 512m -v "$w:/out" -e TEST=test_magazine.py clips-e2e >"$out/magazine.log" 2>&1 & p4=$!
bad=0
wait $p1 || bad=1; wait $p2 || bad=1; wait $p3 || bad=1; wait $p4 || bad=1
for f in unit page magazine extension; do echo "== $f"; tail -${LINES_SHOWN:-4} "$out/$f.log"; done
exit $bad
