"""Compile pinned FTLC C training examples once per compiler; compare static code.

Only explicitly reviewed deterministic programs run, with bounded inputs and
identical argv, locale, working directory shape and libc link path.
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

root = Path.cwd()
out = root / "artifacts"
sources = root / "ftlc/src/tools/train"
driver = root / "compiler/target/debug/ticc"
compare = root / "compiler/tools/code-quality/compare.py"
expected = set("app cleanup files hello ints mapped math memory posix printf simd stdin_threads stdlib text threads time timestr usage".split())
execution = {
    "cleanup": ([], b""), "files": ([], b"hello\n"), "hello": ([], b""),
    "mapped": ([], b""), "stdin_threads": ([], b"1\n-2\n7\n"),
    "stdlib": ([], b""), "threads": ([], b""),
    "timestr": ([], b""), "usage": ([], b""),
}
# Other files include time/address-dependent output, nonportable declarations,
# undefined/unsequenced expression behavior, or target-specific instructions.
# Keep them compile-only even when both objects are available.
def launch(cmd, directory, log, *, data=b"", executable=None, env=None, timeout=90):
    with log.open("wb") as stdout, log.with_suffix(".err").open("wb") as stderr:
        try:
            return subprocess.run(cmd, cwd=directory, input=data, stdout=stdout,
                                  stderr=stderr, executable=executable, env=env,
                                  timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            return "TIMEOUT"

def expand(cmd, source, output):
    return [part.replace("{src}", str(source)).replace("{out}", str(output)) for part in cmd]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert {p.stem for p in sources.glob("*.c")} == expected
rows = []
for source in sorted(sources.glob("*.c")):
    name = source.stem
    dest = out / name
    dest.mkdir()
    extra = ["-mavx2", "-mpopcnt"] if name == "simd" else []
    if name in {"app", "threads", "stdin_threads"}:
        extra = ["-pthread"]
    ref = ["timeout", "90", "gcc", "-O2", "-g0", "-std=gnu17", "-fcf-protection=none", *extra, "-c", "{src}", "-o", "{out}"]
    cand = ["timeout", "90", str(driver), "-O2", "-g0", *extra, "-c", "{src}", "-o", "{out}"]
    row = {"name": name, "source": str(source.relative_to(root/"ftlc")),
           "source_sha256": sha(source), "reference_command": ref, "candidate_command": cand}
    rows.append(row)
    rc = launch([sys.executable, str(compare), str(source), "--static-only", "--output", str(dest),
                 "--reference", shlex.join(ref), "--candidate", shlex.join(cand)],
                root, dest/"compare.log", timeout=200)
    # compare.py stops if reference compilation fails, so compile the candidate
    # independently only if the reference object was never produced.
    if not (dest/"reference.o").exists() and rc != "TIMEOUT":
        row["candidate_after_reference_failure"] = launch(expand(cand, source, dest/"candidate.o"), root, dest/"candidate-only.log")
    ref_ok = (dest/"reference.o").is_file()
    cand_ok = (dest/"candidate.o").is_file()
    if rc == "TIMEOUT":
        row["status"] = "COMPARISON_TIMEOUT"
    elif not ref_ok:
        row["status"] = "REFERENCE_FAILURE_CANDIDATE_OK" if cand_ok else "BOTH_BUILD_FAILURE"
    elif not cand_ok:
        row["status"] = "CANDIDATE_BUILD_FAILURE" if (dest/"reference.asm").is_file() else "COMPARISON_ERROR"
    elif rc or not (dest/"report.json").exists():
        row["status"] = "COMPARISON_ERROR"
    else:
        report = json.loads((dest/"report.json").read_text())
        assert report["mode"] == "static"
        row["status"] = "COMPARED"
        row["totals"] = report["totals"]
    for side in ("reference", "candidate"):
        obj = dest/(side+".o")
        if obj.is_file():
            if launch(["objdump", "-drw", str(obj)], root, dest/(side+".reloc.asm")) != 0:
                row["status"] = "COMPARISON_ERROR"
    if row["status"] == "COMPARED" and name in execution:
        args, data = execution[name]
        row["execution"] = {"argv": ["train", *args], "stdin_sha256": hashlib.sha256(data).hexdigest()}
        for side in ("reference", "candidate"):
            exe = dest/(side+".exe")
            link_rc = launch(["gcc", "-no-pie", str(dest/(side+".o")), "-lm", "-pthread", "-o", str(exe)], root, dest/(side+".link.log"))
            row["execution"][side+"_link"] = link_rc
            if link_rc != 0:
                continue
            cwd = dest/side
            cwd.mkdir()
            env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TZ": "UTC", "HOME": str(cwd)}
            row["execution"][side+"_exit"] = launch(["train", *args], cwd, cwd/"stdout.log", executable=str(exe), data=data, env=env, timeout=15)
            row["execution"][side+"_stdout"] = sha(cwd/"stdout.log")
            row["execution"][side+"_stderr"] = sha(cwd/"stdout.err")
        e = row["execution"]
        if e.get("reference_link") != 0:
            e["status"] = "REFERENCE_LINK_FAILURE"
        elif e.get("candidate_link") != 0:
            e["status"] = "CANDIDATE_LINK_FAILURE"
        elif e.get("reference_exit") != 0:
            e["status"] = "REFERENCE_EXECUTION_FAILURE"
        elif e.get("candidate_exit") != 0:
            e["status"] = "CANDIDATE_EXECUTION_FAILURE"
        elif any(e["reference_"+k] != e["candidate_"+k] for k in ("stdout", "stderr")):
            e["status"] = "OUTPUT_MISMATCH"
        else:
            e["status"] = "OUTPUT_PARITY"
    (out/"results.json").write_text(json.dumps(rows, indent=2)+"\n")

with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
    for row in rows:
        print(row["name"], row["status"], row.get("totals"), row.get("execution", {}).get("status"), file=summary)
if any(row["status"] in {"COMPARISON_ERROR", "COMPARISON_TIMEOUT"} for row in rows) or not any(row["status"] == "COMPARED" for row in rows):
    raise SystemExit("Comparison infrastructure failure or no comparable cases")
