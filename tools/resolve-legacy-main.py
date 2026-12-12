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

# Remaining references introduced independently on main.  In exhaustive
# matches the canonical alternatives already exist; do not duplicate them.
def remove_retired_alternatives(s):
    s=re.sub(r'\s*\|\s*Op::(?:Load|Store)(?:I32|I64|Ptr64|Pointer)\((?:\.\.|_)\)', '', s)
    s=re.sub(r'\s*\|\s*Op::Call(?:I32|I64|Ptr64|Pointer|Void)\s*\{\s*\.\.\s*\}', '', s)
    return s
modify("crates/ir/src/body_features.rs",remove_retired_alternatives)
modify("crates/ir/src/typed_memory_provenance.rs",lambda s: replace_exact(s,
    "Op::CallI32{symbol,..}|Op::CallI64{symbol,..}|Op::CallPtr64{symbol,..}\n                |Op::CallPointer{symbol,..}|Op::CallVoid{symbol,..}",
    "Op::CallDirectTyped{symbol,..}"))
modify("crates/ir/tests/unit/native_opcode_text.rs",lambda s:s.replace("Op::CallI32","Op::CallDirectTyped"))
modify("crates/backend/src/native_integer.rs",lambda s:remove_retired_alternatives(
    s.replace("| Op::PtrOffset {..} | Op::LoadI32(_) | Op::LoadI64(_)\n        | Op::LoadPointer(_) | Op::StoreI32(..) | Op::StoreI64(..)\n        | Op::StorePointer(..))",
        "| Op::PtrOffset {..} | Op::LoadTyped{..} | Op::StoreTyped{..}))")))
modify("crates/backend-wasm/src/scalar.rs",lambda s:replace_exact(s,
    "| Op::LoadI32(..) | Op::LoadI64(..) | Op::LoadPtr64(..) | Op::LoadPointer(..)\n            | Op::StoreI32(..) | Op::StoreI64(..) | Op::StorePtr64(..) | Op::StorePointer(..)",
    "| Op::LoadTyped{..} | Op::StoreTyped{..}"))

# M6 load reuse must distinguish exact SSA TypeIds (including distinct
# function-pointer signatures), and only skip disjoint *32-bit* stores.
def reconcile_memoryssa_loads(s):
    s=s.replace("TypedFunction, TypedSsaModule","ResultType, TypedInstruction, TypedFunction, TypedSsaModule")
    s=s.replace("enum LoadKind { I32, I64, Ptr64, Narrow(u8, bool) }",
        "enum LoadKind { Typed(u32), Narrow(u8, bool) }")
    s=replace_exact(s,"fn key(op: &Op) -> Option<(LoadKind, ValueId)> {\n    match op {\n        Op::LoadI32(p) => Some((LoadKind::I32, *p)),\n        Op::LoadI64(p) => Some((LoadKind::I64, *p)),\n        Op::LoadPtr64(p) => Some((LoadKind::Ptr64, *p)),",
        """fn key(inst: &TypedInstruction) -> Option<(LoadKind, ValueId)> {
    match &inst.op {
        Op::LoadTyped{address,..} => match inst.ty {
            ResultType::Value(ty)=>Some((LoadKind::Typed(ty.0),*address)),
            ResultType::Effect=>None,
        },""")
    s=s.replace("    f: &TypedFunction,\n)", "    f: &TypedFunction,\n    i32_ty: Option<compiler_ir::types::TypeId>,\n)")
    s=replace_exact(s,"    let direct_scalar_stores: HashMap<u32, u32>",
        """    let value_types: HashMap<_,_> = f.blocks.iter().flat_map(|b|
        b.params.iter().map(|p|(p.id,p.ty)).chain(b.instructions.iter().filter_map(|i|
            match i.ty {ResultType::Value(ty)=>Some((i.id,ty)),_=>None}))).collect();
    let direct_scalar_stores: HashMap<u32, u32>""")
    s=s.replace("Op::StoreI32(address, _) =>","Op::StoreTyped{address,value,..} if i32_ty.is_some() && value_types.get(&value).copied()==i32_ty =>")
    s=s.replace("key(&inst.op)","key(inst)").replace("kind == LoadKind::I32","i32_ty.is_some_and(|ty|kind==LoadKind::Typed(ty.0))")
    s=s.replace("module.functions.iter().map(plan_redundant_loads)",
        "module.functions.iter().map(|f|plan_redundant_loads(f,module.types.legacy(compiler_ir::Type::I32).ok()))")
    return s
modify("crates/opt/src/typed_memory_ssa_loads.rs",reconcile_memoryssa_loads)

# Test-only constructors with an existing explicit result TypeId.
# These paths do not infer a value's type from its opcode.
def migrate_explicit_test(s):
    s=re.sub(r'Op::Load(?:I32|I64|Ptr64|Pointer)\((\w+(?:\([^()]*\))?)\)',r'Op::LoadTyped{address:\1,alignment:1}',s)
    s=re.sub(r'Op::Store(?:I32|I64|Ptr64|Pointer)\((\w+(?:\([^()]*\))?),\s*(\w+(?:\([^()]*\))?)\)',r'Op::StoreTyped{address:\1,value:\2,alignment:1}',s)
    return re.sub(r'Op::Call(?:I32|I64|Ptr64|Pointer|Void)\b','Op::CallDirectTyped',s)
for path in [
    "crates/backend-riscv64/tests/leaf.rs",
    "crates/backend-wasm/tests/scalar_fp.rs",
    "crates/backend-x86/tests/bt4_generated_production.rs",
    "crates/backend-x86/tests/exception_physical_runtime.rs",
    "crates/backend-x86/tests/support/x7_s4_indirect_pointer_inventory.rs",
    "crates/backend-x86/tests/x7_g10_n10_real_ssa_native.rs",
    "crates/backend-x86/tests/x7_g10_n7_real_ssa_native.rs",
    "crates/backend-x86/tests/x7_g10_n8_fault_context_native.rs",
    "crates/backend-x86/tests/x7_ip7i_folded_sib_memory.rs",
    "crates/opt/tests/m6_overhead.rs",
    "crates/opt/tests/m6_typeid_memoryssa_stress.rs",
    "crates/opt/tests/review_aarch64_16incoming_two_calls.rs",
    "crates/opt/tests/review_aarch64_local_wide_call_frame.rs",
    "crates/opt/tests/review_aarch64_mixed_global_escape_loop.rs",
    "crates/opt/tests/review_aarch64_mixed_phi_critical_call.rs",
    "crates/opt/tests/review_aarch64_nested_same_successor_phi.rs",
    "crates/opt/tests/review_aarch64_overlap_dual_callback.rs",
    "crates/opt/tests/review_aarch64_two_wide_call_frame.rs",
]:
    modify(path,migrate_explicit_test)

print("RESOLVED_PATH_COUNT",len(stages))
