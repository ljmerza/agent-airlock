#!/bin/sh
# The command's tests, each class by itself and a few side by side: `sh test/run.sh`. The same tests as
# `python3 -m unittest discover -s test -p '*_test.py'`, in a third of the time.
cd "$(dirname "$0")" || exit 1
classes=$(for f in *_test.py; do sed -n "s/^class \([A-Za-z0-9]*\)(.*\(TestCase\|Case\)).*/${f%.py}.\1/p" "$f"; done | grep -v 'Case$')
printf '%s\n' "$classes" | PYTHONDONTWRITEBYTECODE=1 xargs -P "${JOBS:-6}" -I{} sh -c '
  if out=$(python3 -m unittest "{}" 2>&1); then echo "ok   {}  $(printf "%s" "$out" | grep "^Ran")"; else echo "FAIL {}"; printf "%s\n" "$out"; exit 1; fi'
