from pathlib import Path
import json
import subprocess
import sys

def git(*args):
    return subprocess.check_output(["git", *args])

def stage_entries():
    entries = {}
    for record in git("ls-files", "-s", "-z").split(b"\0"):
        if not record:
            continue
        metadata, path = record.decode().split("\t", 1)
        mode, sha, stage = metadata.split()
        entries.setdefault(path, {})[stage] = [mode, sha]
    return entries

root = Path(sys.argv[1]).resolve()
manifest = json.loads((root / "candidate-overlay.json").read_text())
entries = stage_entries()
expected_conflicts = {name for name, by_stage in manifest["files"].items() if "0" not in by_stage} | set(manifest["deleted"])
assert expected_conflicts == {name for name, by_stage in entries.items() if "0" not in by_stage}
for name, by_stage in (manifest["files"] | manifest["deleted"]).items():
    assert entries[name] == by_stage, (name, entries[name], by_stage)
    if "2" in by_stage:
        Path(name).write_bytes(git("show", f":2:{name}"))
overlay = subprocess.check_output(["gzip", "-dc", str(root / "candidate-overlay.patch.gz")])
subprocess.run(["git", "apply", "--whitespace=nowarn"], input=overlay, check=True)
for name in manifest["deleted"]:
    subprocess.run(["git", "rm", "-f", "--", name], check=True)
subprocess.run(["git", "add", "--", *manifest["files"]], check=True)
assert not git("ls-files", "-u")
