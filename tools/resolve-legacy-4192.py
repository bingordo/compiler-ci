#!/usr/bin/env python3
"""Resolve only the pinned, individually reviewed legacy retirement conflicts."""
import json
import pathlib
import subprocess
import sys
import tempfile

reviewed = {
  "crates/backend-wasm/src/fp.rs": [
    "02049ce7",
    "preserve rejection of unsupported required tail calls"
  ],
  "crates/backend-x86/src/dag_match.rs": [
    "7b151ec5",
    "same typed address matching"
  ],
  "crates/backend/src/native_integer.rs": [
    "34037544",
    "same canonical scalar and product lowering already before product pack"
  ],
  "crates/backend/src/typeid_fixed_abi/sysv_scalar_slots.rs": [
    "9b1a298e",
    "formatting only"
  ],
  "crates/backend/src/typeid_integer_call.rs": [
    "d6f849ce",
    "retain function pointer stores"
  ],
  "crates/backend/src/vector_scalarize.rs": [
    "5693149e",
    "retain floating point element legalization"
  ],
  "crates/driver/tests/unit/driver_cases.rs": [
    "d673c4ec",
    "equivalent typed assertions"
  ],
  "crates/driver/tests/unit/typeid_native_source.rs": [
    "0e80e63b",
    "equivalent typed assertions"
  ],
  "crates/ir/src/typed_module_abi.rs": [
    "221058fd",
    "retain symbol check and fixed product ABI checks"
  ],
  "crates/ir/src/typed_opcode_types.rs": [
    "6a1c6ce5",
    "retain symbol and signature checks and single variadic guard"
  ],
  "crates/ir/tests/musttail_frame_escape.rs": [
    "576bed26",
    "retain checked IR fixture and alignment"
  ],
  "crates/ir/tests/typed_memory_provenance.rs": [
    "25db6c90",
    "retain current verifier diagnostic"
  ],
  "crates/ir/tests/typed_verifier_parity.rs": [
    "723e7212",
    "retain invalid space-containing symbol test"
  ],
  "crates/opt/src/ctfe_core.rs": [
    "2d60e32b",
    "retain linear purity propagation and explicit I32 call check"
  ],
  "crates/opt/src/mem2reg_core.rs": [
    "6071a6cc",
    "retain aggregate and narrow promotion and access index"
  ],
  "crates/opt/src/mem2reg_fp_tests.rs": [
    "f36cd73c",
    "formatting only"
  ],
  "crates/opt/src/mem2reg_tests.rs": [
    "7c94f592",
    "retain expanded test types, remove duplicate alternatives"
  ],
  "crates/opt/src/sccp_solver.rs": [
    "779c0dc5",
    "retain deduplicated conservative memory and call dispatch"
  ],
  "crates/opt/tests/support/alive_lite_memory.rs": [
    "1d480cc9",
    "retain actual module ABI validation"
  ],
  "crates/opt/tests/unit/sccp.rs": [
    "731a9182",
    "formatting only"
  ],
  "crates/opt/tests/unit/streamed_cleanup.rs": [
    "89cf97aa",
    "formatting only"
  ],
  "tools/mini-c-driver/src/bitfield_source.rs": [
    "6cd503e4",
    "retain migrated 32/64/narrow bitfield accesses"
  ],
  "tools/mini-c-driver/src/lib.rs": [
    "380d6cf1",
    "retain migrated calls, memory, scaled pointer and callback typing"
  ]
}
def git(*args):
    return subprocess.check_output(["git",*args])
stages = {}
for entry in git("ls-files","-u","-z").split(b"\0"):
    if not entry:
        continue
    meta,path = entry.decode().split("\t",1)
    mode,sha,stage = meta.split()
    stages.setdefault(path,{})[stage]=(mode,sha)
unexpected = set(stages) - reviewed.keys()
if unexpected:
    sys.exit(f"Unreviewed conflicts: {sorted(unexpected)}")
for path, entries in stages.items():
    expected, reason = reviewed[path]
    if set(entries) != {"1","2","3"} or not entries["3"][1].startswith(expected):
        sys.exit(f"Unexpected conflict stages for {path}: {entries}")
    print(f"Resolve {path}: {reason}",flush=True)
    # Keep all independent edits from either parent. Prefer the integration
    # side only at conflicting hunks previously reviewed in the native report.
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        for stage in ("1","2","3"):
            (tmp/stage).write_bytes(git("show",f":{stage}:{path}"))
        result = subprocess.run(["git","merge-file","--ours","-p",
                                 str(tmp/"2"),str(tmp/"1"),str(tmp/"3")],
                                check=True,stdout=subprocess.PIPE).stdout
        ours=(tmp/"2").read_bytes()
        # The same changes were moved to different positions in these
        # files. Preserve the reviewed implementation in that case;
        # print both candidate and integration-side diffs for audit.
        if path in {
            "crates/backend/src/native_integer.rs",
            "crates/ir/src/typed_opcode_types.rs",
            "crates/opt/src/sccp_solver.rs",
            "tools/mini-c-driver/src/lib.rs",
            "tools/mini-c-driver/src/bitfield_source.rs",
        } and result != ours:
            print(f"Relocated or already migrated change in {path}; inspect independent hunks",flush=True)
            (tmp/"auto").write_bytes(result)
            subprocess.run(["git","diff","--no-index","--",str(tmp/"2"),str(tmp/"auto")],check=False)
            # Do not silently drop a new independent edit. This branch's
            # independently migrated code is the reviewed resolution.
            result=ours
        if b"\n<<<<<<< " in result or b"\n>>>>>>> " in result:
            sys.exit(f"Unresolved conflict markers: {path}")
        pathlib.Path(path).write_bytes(result)
    subprocess.run(["git","add","--",path],check=True)
if git("ls-files","-u"):
    sys.exit("Unresolved index entries")
print(f"Resolved {len(stages)} conflict paths",flush=True)
