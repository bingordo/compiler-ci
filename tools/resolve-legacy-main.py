#!/usr/bin/env python3
"""Pinned native integration: keep newer main implementations and port typed memory.
The published tree is a candidate, not permission to merge without validation.
"""
import base64
import json
import pathlib
import re
import subprocess
import sys
import tempfile

WHOLE = set([".github/workflows/core.yml","crates/backend-wasm/src/fp.rs","crates/backend-x86/src/dag_match.rs","crates/backend-x86/src/dag_match_tests.rs","crates/driver/src/wasm32_source.rs","crates/ir/src/musttail.rs","crates/ir/src/native_binary_v1.rs","crates/ir/src/typed_memory_provenance.rs","crates/ir/src/typed_opcode_types.rs","crates/ir/tests/fixtures/verifier_cases/abi_external_variadic_call.ir","crates/ir/tests/native_fixture_text.rs","crates/opt/src/ssa_alias_rewrite.rs","crates/opt/src/sccp_solver.rs","crates/opt/src/typed_inline.rs"])
HUNKS = set(["crates/backend-x86/src/machine_typeid.rs","crates/backend-x86/tests/m4_8_ssa_tls_native.rs","crates/backend-x86/tests/unit/typeid_fp_staged_native.rs","crates/ir/src/tls.rs","crates/ir/tests/body_feature_hooks.rs","crates/ir/tests/type_context.rs","crates/ir/tests/unit/lib.rs","crates/opt/src/local_forward_tests.rs","crates/opt/src/mem2reg_core.rs","crates/opt/src/mem2reg_tests.rs","crates/opt/tests/alive_lite.rs","crates/opt/tests/global_memory_profile.rs","crates/opt/tests/loop_trap_semantics.rs","crates/opt/tests/mem2reg_native.rs","crates/opt/tests/typed_dse.rs","crates/opt/tests/typed_global_memory.rs","crates/opt/tests/typed_if_conversion_native.rs","crates/opt/tests/typed_inline_memory_native.rs","crates/opt/tests/typed_mem2reg.rs","crates/opt/tests/typeid_fuzz_memory_cfg_targeted.rs","crates/opt/tests/typeid_native_memory_call.rs"])
def git(*args):
    return subprocess.check_output(["git",*args])
def replace_exact(source,old,new):
    if source.count(old)!=1:
        raise RuntimeError("unexpected source anchor: "+old[:100])
    return source.replace(old,new)
def modify(path,fn):
    p=pathlib.Path(path)
    p.write_text(fn(p.read_text()))
    subprocess.run(["git","add","--",path],check=True)
stages={}
for record in git("ls-files","-u","-z").split(b"\0"):
    if not record:
        continue
    meta,path=record.decode().split("\t",1)
    mode,sha,stage=meta.split()
    stages.setdefault(path,{})[stage]=(mode,sha)
unexpected=set(stages)-(WHOLE|HUNKS)
if unexpected:
    sys.exit("Unreviewed paths: "+str(sorted(unexpected)))
for path,entries in sorted(stages.items()):
    if set(entries)!={"1","2","3"}:
        sys.exit("Unreviewed conflict shape: "+path)
    if path in WHOLE:
        # Newer implementations were separately migrated. Preserve the
        # main CI, shared visitors/indexes, source proof and DAG structure.
        result=git("show",f":2:{path}")
    else:
        # Preserve independent changes and source location fields.
        with tempfile.TemporaryDirectory() as d:
            tmp=pathlib.Path(d)
            for stage in ("1","2","3"):
                (tmp/stage).write_bytes(git("show",f":{stage}:{path}"))
            result=subprocess.run(["git","merge-file","--ours","-p",
                str(tmp/"2"),str(tmp/"1"),str(tmp/"3")],
                stdout=subprocess.PIPE,check=True).stdout
    pathlib.Path(path).write_bytes(result)
    subprocess.run(["git","add","--",path],check=True)
    print("Resolved",path,"main implementation" if path in WHOLE else "main conflict hunks")
if git("ls-files","-u"):
    sys.exit("Unresolved index entries")

# Reconcile the main dead-home event inventory with the TypeId owned
# pointer check. Retain same-slot alias blocking (compare ValueIds).
def reconcile_mem2reg(s):
    s=replace_exact(s,
        "    eliminate_dead_pointer_homes_with_events(function, None)",
        """    eliminate_dead_pointer_homes_with_events(function, |ty| matches!(
        types.get(ty),Some(compiler_ir::types::TypeKind::Pointer{address_space:0}
            |compiler_ir::types::TypeKind::FunctionPointer{address_space:0,..})), None)""")
    s=replace_exact(s,
        "    mut events:Option<&mut Vec<PromotedMemoryEvent>>,\n)->usize {",
        """    is_pointer_type:impl Fn(TypeId)->bool,
    mut events:Option<&mut Vec<PromotedMemoryEvent>>,
)->usize {
    let value_types=value_types(function);
    let is_pointer=|id|value_types.get(&id).copied().is_some_and(&is_pointer_type);""")
    s=replace_exact(s,
        """let store=matches!(inst.op,Op::StorePtr64(ptr,_) | Op::StorePointer(ptr,_)
                if dead.contains(&ptr));""",
        """let store=matches!(inst.op,Op::StoreTyped{address:ptr,value,..}
                if dead.contains(&ptr) && is_pointer(value));""")
    s=replace_exact(s,"eliminate_dead_pointer_homes_with_events(function,store_events.as_deref_mut())",
        "eliminate_dead_pointer_homes_with_events(function,|ty|ptr_type==Some(ty),store_events.as_deref_mut())")
    return s
modify("crates/opt/src/mem2reg_core.rs",reconcile_mem2reg)

def reconcile_mem2reg_tests(s):
    s=replace_exact(s,"inst(2,Op::StorePtr64(v(1),v(0))),","inst(2,Op::StoreTyped{address:v(1),value:v(0),alignment:1}),")
    s=replace_exact(s,"inst(4,Op::LoadPtr64(v(3))),",
        "TypedInstruction{loc:Default::default(),id:v(4),ty:ResultType::Value(PTR),op:Op::LoadTyped{address:v(3),alignment:1}},")
    s=replace_exact(s,"inst(5,Op::LoadI32(v(4))),","inst(5,Op::LoadTyped{address:v(4),alignment:1}),")
    s=replace_exact(s,"assert_eq!(super::eliminate_dead_pointer_homes(&mut f),0);",
        "let types=module(&f).types;\n    assert_eq!(super::eliminate_dead_pointer_homes(&mut f,&types),0);")
    # Any mechanically introduced test constructors need the new loc.
    s=re.sub(r"TypedInstruction\s*\{\s*(?=id\s*:)", "TypedInstruction{loc:Default::default(),",s)
    return s
modify("crates/opt/src/mem2reg_tests.rs",reconcile_mem2reg_tests)

# Avoid duplicate SSA definitions in the unrelated DAG fixtures.
def reconcile_dag_tests(s):
    s=replace_exact(s,"params: vec![TypedParameter { id: ValueId(0), ty:PTR }, TypedParameter {id:ValueId(3),ty:I32}, TypedParameter {id:ValueId(4),ty:PTR}],",
        "params: vec![TypedParameter { id: ValueId(0), ty:PTR }],")
    s=replace_exact(s,"for (op,ty) in memory_ops {\n            let mut block = fixture(-7);",
        """for (op,ty) in memory_ops {
            let mut block = fixture(-7);
            block.params.extend([TypedParameter{id:ValueId(3),ty:I32},TypedParameter{id:ValueId(4),ty:PTR}]);""")
    return s
modify("crates/backend-x86/src/dag_match_tests.rs",reconcile_dag_tests)

def reconcile_sccp(s):
    # Existing early exhaustive arm owns typed operations; remove redundant
    # alternatives if the main-side migration added them again.
    if s.count("Op::LoadTyped { .. }")>1:
        s=s.replace("| Op::LoadTyped { .. } | Op::LoadNarrow { .. }","| Op::LoadNarrow { .. }",1)
    if s.count("Op::StoreTyped { .. }")>1:
        s=s.replace("| Op::StoreTyped { .. } | Op::StoreNarrow { .. }","| Op::StoreNarrow { .. }",1)
    if "Op::CallDirectRequired" in s:
        s=s.replace("| Op::CallDirectTyped { .. }\n    )","| Op::CallDirectTyped { .. } | Op::CallDirectRequired { .. }\n    )",1)
    return s
modify("crates/opt/src/sccp_solver.rs",reconcile_sccp)
# The original native staged patch introduces five new fixture constructors
# from before source locations became mandatory. Do not rewrite existing
# constructors or production locations; initialize only these test values.
for path, changes in {
    "crates/ir/tests/typed_verifier_generated.rs": [
        ("TypedInstruction { id: v(n), ty, op }",
         "TypedInstruction { loc: Default::default(), id: v(n), ty, op }"),
        ("TypedInstruction { id: v(b+3), ty: ResultType::Value(I32), op: Op::LoadTyped",
         "TypedInstruction { loc: Default::default(), id: v(b+3), ty: ResultType::Value(I32), op: Op::LoadTyped"),
    ],
    "crates/ir/tests/typed_verifier_parity.rs": [
        ("TypedInstruction { id: v(id), ty, op }",
         "TypedInstruction { loc: Default::default(), id: v(id), ty, op }"),
    ],
    "crates/opt/tests/support/alive_lite_memory.rs": [
        ("Instruction{id:id(10),ty:ResultType::Value(I64),op:Op::LoadTyped",
         "Instruction{loc:Default::default(),id:id(10),ty:ResultType::Value(I64),op:Op::LoadTyped"),
        ("Instruction{id:id(6),ty:ResultType::Value(I64),op:Op::LoadTyped",
         "Instruction{loc:Default::default(),id:id(6),ty:ResultType::Value(I64),op:Op::LoadTyped"),
    ],
}.items():
    def add_locations(source):
        for old,new in changes:
            if old in source:
                source=replace_exact(source,old,new)
            elif new not in source:
                raise RuntimeError("Unreviewed fixture constructor: "+path)
        return source
    modify(path,add_locations)
# Clean only the three whitespace regressions reported by git diff --check.
modify("crates/ir/src/lib.rs",lambda s: s.replace(
    "Op::AtomicLoad {address:value,..}  \n",
    "Op::AtomicLoad {address:value,..}\n"))
modify("crates/ir/src/semantics.rs",lambda s: s.replace(
    "Op::Fp(crate::native_fp_vector_semantics::FpOp::Load { .. }) \n",
    "Op::Fp(crate::native_fp_vector_semantics::FpOp::Load { .. })\n").replace(
    "Op::Fp(crate::native_fp_vector_semantics::FpOp::Store { .. }) \n",
    "Op::Fp(crate::native_fp_vector_semantics::FpOp::Store { .. })\n"))
print("RESOLVED_PATH_COUNT",len(stages))
