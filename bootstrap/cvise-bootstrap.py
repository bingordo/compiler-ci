#!/usr/bin/env python3
"""Bounded C-Vise reduction of real GCC-valid native frontend rejections."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

# Only stable, recognized failure classes are admitted initially. Do not
# reduce arbitrary exit codes, crashes or timeouts without a stronger oracle.
PATTERNS = (
    r"over[- ]aligned aggregate[^\n]*",
    r"aggregate alignment[^\n]*",
    r"population count[^\n]*",
    r"unsupported[^\n]*aggregate[^\n]*",
    r"rejected source:[^\n]*",
)

def run(argv, cwd, seconds):
    try:
        p = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=seconds)
        return p.returncode, p.stdout.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return 124, ""

def check(source, work, command):
    rc, _ = run(["gcc", "-std=gnu11", "-fsyntax-only", str(source)], work, 90)
    if rc:
        return None
    out = work / "candidate.o"
    out.unlink(missing_ok=True)
    rc, log = run([s.replace("{input}", str(source)).replace("{output}", str(out))
                   for s in command], work, 90)
    if rc not in (1, 2):
        return None
    for pattern in PATTERNS:
        m = re.search(pattern, log, re.I)
        if m:
            # Exact diagnostic text, not only a broad regex or exit status.
            return rc, m.group(0).strip()
    return None

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--frontend")
    p.add_argument("--root", type=Path)
    p.add_argument("--work", type=Path)
    p.add_argument("--command")
    p.add_argument("--predicate", type=Path)
    a = p.parse_args()
    if a.predicate:
        cfg = json.loads(a.predicate.read_text())
        return int(check(Path.cwd() / "reduced.c", Path.cwd(), cfg["command"])
                   != tuple(cfg["signature"]))
    a.work.mkdir(parents=True, exist_ok=True)
    command = json.loads(a.command)
    seen = set()
    for source in sorted(a.root.rglob("*.c"), key=lambda f: f.stat().st_size):
        if not source.stat().st_size:
            continue
        probe = a.work / "probe"
        probe.mkdir(exist_ok=True)
        signature = check(source.resolve(), probe, command)
        if signature is None or signature in seen:
            continue
        seen.add(signature)
        work = a.work / str(len(seen))
        work.mkdir(exist_ok=True)
        candidate = work / "reduced.c"
        shutil.copyfile(source, candidate)
        config = work / "predicate.json"
        config.write_text(json.dumps({"command": command, "signature": signature}))
        script = work / "interesting.sh"
        import shlex
        script.write_text("#!/bin/sh\nexec " + shlex.join(
            [sys.executable, str(Path(__file__).resolve()), "--predicate", str(config)]) + "\n")
        script.chmod(0o700)
        if check(candidate, work, command) != signature:
            print(f"{a.frontend}: failure {len(seen)} not reproducible after relocation")
            continue
        with (work / "cvise.log").open("wb") as log:
            try:
                subprocess.run(["cvise", "--n", "2", "--timeout", "190",
                                str(script), "reduced.c"], cwd=work, stdout=log,
                               stderr=subprocess.STDOUT, timeout=600)
            except subprocess.TimeoutExpired:
                pass
        if check(candidate, work, command) == signature:
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            print(f"{a.frontend}: confirmed failure {len(seen)} "
                  f"bytes {source.stat().st_size}->{candidate.stat().st_size} sha256={digest}")
        else:
            print(f"{a.frontend}: final candidate not interesting")
    print(f"{a.frontend}: distinct recognized failures={len(seen)}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
