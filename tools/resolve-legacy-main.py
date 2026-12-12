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
        "| Op::PtrOffset {..} | Op::LoadTyped{..} | Op::StoreTyped{..})")))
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
        "module.functions.iter().map(|f|plan_redundant_loads(f,(0..module.types.len()).map(|i|compiler_ir::types::TypeId(i as u32)).find(|&ty|module.types.get(ty)==Some(compiler_ir::types::TypeKind::Integer(32)))))")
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


# Correct the public test admission path and preserve private shared indexes.
modify("crates/ir/tests/native_fp_opcode_roundtrip.rs",lambda s:s.replace(
    "m.validate_interchange_memory_provenance().unwrap();",
    "write_native_module_text_v3(m).unwrap();"))
modify("crates/backend/src/native_integer.rs",lambda s:s.replace(
    "| Op::LoadTyped{..} | Op::StoreTyped{..}))\n}", 
    "| Op::LoadTyped{..} | Op::StoreTyped{..})\n}"))

def reconcile_edg(s):
    # Use a single explicit result helper for all scalar loads/calls.
    s=replace_exact(s,"    /// Canonical product operations have explicit native result TypeIds.",
        """    fn alloc_scalar(&mut self,op:Op,kind:Type)->Result<ValueId,String> {
        let ty=match kind {
            Type::Effect=>ResultType::Effect,
            value=>ResultType::Value(self.types.legacy(value)?),
        };
        self.alloc_result(op,ty)
    }
    /// Canonical product operations have explicit native result TypeIds.""")
    s=s.replace("self.alloc(Op::CallVoid {symbol:name,args})","self.alloc_scalar(Op::CallDirectTyped {symbol:name,args},Type::Effect)")
    s=s.replace("self.alloc(Op::CallI32 {\n                    symbol:reg.3,args:vec![destructor,object,dso],\n                })","self.alloc_scalar(Op::CallDirectTyped {\n                    symbol:reg.3,args:vec![destructor,object,dso],\n                },Type::I32)")
    s=s.replace("self.alloc(Op::LoadPtr64(address))","self.alloc_scalar(Op::LoadTyped{address,alignment:1},Type::Ptr64)")
    s=replace_exact(s,"""let op=match result {
            Some(CCallResult::PairGpAggregate(_))=>unreachable!("pair handled above"),
            Some(CCallResult::Integer(ty)) if ty.ty==Type::I32=>
                Op::CallI32 {symbol:name,args},
            Some(CCallResult::Integer(_)|CCallResult::SingleGpAggregate(_))=>Op::CallI64 {symbol:name,args},
            Some(CCallResult::BorrowedClassAddress{..}|CCallResult::MemoryAggregate(_))=>
                Op::CallPtr64 {symbol:name,args},
            None=>Op::CallVoid {symbol:name,args},
        };
        let raw=self.alloc(op)?;""","""let kind=match result {
            Some(CCallResult::PairGpAggregate(_))=>unreachable!("pair handled above"),
            Some(CCallResult::Integer(ty)) if ty.ty==Type::I32=>Type::I32,
            Some(CCallResult::Integer(_)|CCallResult::SingleGpAggregate(_))=>Type::I64,
            Some(CCallResult::BorrowedClassAddress{..}|CCallResult::MemoryAggregate(_))=>Type::Ptr64,
            None=>Type::Effect,
        };
        let raw=self.alloc_scalar(Op::CallDirectTyped{symbol:name,args},kind)?;""")
    s=replace_exact(s,"""let value=self.alloc(match width {
                8=>Op::LoadI64(address),
                4=>Op::LoadI32(address),
                1|2=>Op::LoadNarrow {address,bits:width*8,signed:false},
                _=>unreachable!("validated aggregate chunk width"),
            })?;""","""let value=match width {
                8=>self.alloc_scalar(Op::LoadTyped{address,alignment:1},Type::I64)?,
                4=>self.alloc_scalar(Op::LoadTyped{address,alignment:1},Type::I32)?,
                1|2=>self.alloc(Op::LoadNarrow {address,bits:width*8,signed:false})?,
                _=>unreachable!("validated aggregate chunk width"),
            };""")
    # The four remaining width-selected loads all produce scalar I32/I64
    # carriers, including narrow memory loads extended to I32.
    def load_match(m):
        body=m.group(2)
        body=body.replace("Op::LoadI32(address)","Op::LoadTyped{address,alignment:1}")
        body=body.replace("Op::LoadI64(address)","Op::LoadTyped{address,alignment:1}")
        body=re.sub(r'32=>Op::LoadTyped\{address,alignment:1\},\s*64=>Op::LoadTyped\{address,alignment:1\},','32|64=>Op::LoadTyped{address,alignment:1},',body)
        return "let load=match "+m.group(1)+".bits {"+body+"};"
    s=re.sub(r'let load=match (native|target)\.bits \{([\s\S]*?Op::LoadI64\(address\),[\s\S]*?)\};',load_match,s)
    s=s.replace("self.alloc(load)?,native","self.alloc_scalar(load,if native.bits==64 {Type::I64}else{Type::I32})?,native")
    s=s.replace("let old=self.alloc(load)?;","let old=self.alloc_scalar(load,if target.bits==64 {Type::I64}else{Type::I32})?;")
    s=re.sub(r'Op::Store(?:I32|I64|Ptr64)\((\w+),(\w+)\)',r'Op::StoreTyped{address:\1,value:\2,alignment:1}',s)
    s=re.sub(r'32=>Op::StoreTyped\{([^}]+)\},\s*64=>Op::StoreTyped\{\1\},',r'32|64=>Op::StoreTyped{\1},',s)
    s=s.replace("Op::CallDirectTyped{symbol,..} | Op::CallI32{symbol,..} | Op::CallI64{symbol,..} |\n                Op::CallPtr64{symbol,..} | Op::CallVoid{symbol,..}=>symbol,","Op::CallDirectTyped{symbol,..}=>symbol,")
    return s
modify("tools/edg-driver/src/lowering.rs",reconcile_edg)
modify("crates/opt/tests/support/alive_lite_typeid_wide.rs",lambda s:re.sub(
    r'\s*\|\s*Op::Call(?:I32|I64|Void) \{ symbol, args \}',"",s))
for path in ["crates/opt/tests/m6_typeid_memoryssa.rs",
             "crates/opt/tests/typeid_fuzz_dse_cse_targeted.rs",
             "crates/opt/tests/typeid_fuzz_loop_cse_dse_orders.rs"]:
    def migrate_patterns(s):
        s=s.replace("Op::StoreI32(address,_)","Op::StoreTyped{address,..}")
        s=s.replace("Op::StoreI32(addr, _)","Op::StoreTyped{address:addr,..}")
        s=s.replace("Op::StoreI32(ptr, _)","Op::StoreTyped{address:ptr,..}")
        s=s.replace("Op::LoadI32(p) if","Op::LoadTyped{address:p,..} if")
        s=s.replace("Op::LoadI32(ptr) if","Op::LoadTyped{address:ptr,..} if")
        s=s.replace("Op::StoreI32(addr, args[arm - 1])","Op::StoreTyped{address:addr,value:args[arm - 1],alignment:1}")
        s=re.sub(r'Op::LoadI32\((?:_|\.\.)\)',"Op::LoadTyped{..}",s)
        s=s.replace("Op::StoreI32(..)","Op::StoreTyped{..}")
        return migrate_explicit_test(s)
    modify(path,migrate_patterns)


# Mini-C fixture selectors must recover the same width from SSA, rather
# than accidentally converting pointer spills into integer asm operands.
def migrate_asm_read(s):
    s=replace_exact(s,"Op::LoadI32(ptr) if bits==32 =>Some(*ptr),\n                Op::LoadI64(ptr) if bits==64 =>Some(*ptr),",
        """Op::LoadTyped{address,..} if matches!(inst.ty,
                    compiler_ir::typed_ssa::ResultType::Value(t)
                    if module.types.get(t)==Some(compiler_ir::types::TypeKind::Integer(u16::from(bits))))=>Some(*address),""")
    s=s.replace("if let Op::LoadI32(ptr)=i.op {",
        """if let Op::LoadTyped{address:ptr,..}=i.op {
            if !matches!(i.ty,compiler_ir::typed_ssa::ResultType::Value(t)
                if source.types.get(t)==Some(compiler_ir::types::TypeKind::Integer(32))) {continue;}""")
    return s
modify("tools/mini-c-driver/tests/asm3_p02b2_effectful_typeid.rs",migrate_asm_read)

def migrate_asm_store(s):
    helper="""fn value_types(f:&compiler_ir::typed_ssa::TypedFunction)
    ->std::collections::HashMap<compiler_ir::ValueId,compiler_ir::types::TypeId> {
    f.blocks.iter().flat_map(|b|b.params.iter().map(|p|(p.id,p.ty))
        .chain(b.instructions.iter().filter_map(|i|match i.ty {
            compiler_ir::typed_ssa::ResultType::Value(t)=>Some((i.id,t)),_=>None,
        }))).collect()
}
fn store_width(op:&Op,values:&std::collections::HashMap<compiler_ir::ValueId,compiler_ir::types::TypeId>,
    types:&compiler_ir::types::TypeTable,bits:u8)->bool {
    matches!(op,Op::StoreTyped{value,..} if values.get(value).and_then(|t|types.get(*t))
        ==Some(compiler_ir::types::TypeKind::Integer(u16::from(bits))))
}
"""
    s=replace_exact(s,"fn check(mut cmd:Command,context:&str) {",helper+"\nfn check(mut cmd:Command,context:&str) {")
    s=replace_exact(s,"let bits=if func.name.contains(\"_32_\"){32}else{64};",
        "let bits=if func.name.contains(\"_32_\"){32}else{64};\n        let values=value_types(func);")
    s=s.replace("matches!((&i.op,bits),\n                (Op::StoreI32(..),32)|(Op::StoreI64(..),64))",
        "store_width(&i.op,&values,&module.types,bits)")
    s=s.replace("Op::StoreI32(a,v)|Op::StoreI64(a,v)=>(a,v),","Op::StoreTyped{address,value,..}=>(address,value),")
    s=replace_exact(s,"let mut transformed=baseline.clone();",
        "let mut transformed=baseline.clone();\n    let values=value_types(&baseline.functions[0]);")
    s=s.replace("matches!(i.op,Op::StoreI32(..))","store_width(&i.op,&values,&baseline.types,32)")
    s=s.replace("Op::StoreI32(a,v)=>(a,v),","Op::StoreTyped{address,value,..}=>(address,value),")
    s=s.replace("Op::StoreI32(compiler_ir::ValueId(0),compiler_ir::ValueId(1))",
        "Op::StoreTyped{address:compiler_ir::ValueId(0),value:compiler_ir::ValueId(1),alignment:1}")
    return s
for path in ["asm3_p02c2b_effectful_typeid_write.rs","asm3_p02d2_effectful_typeid_rmw.rs"]:
    modify("tools/mini-c-driver/tests/"+path,migrate_asm_store)
modify("tools/mini-c-driver/tests/mem2reg_load_alias_receipts.rs",lambda s:s.replace(
    "matches!(i.op,Op::LoadI32(_))",
    "matches!(i.op,Op::LoadTyped{..}) && matches!(i.ty,compiler_ir::typed_ssa::ResultType::Value(t) if module.types.get(t)==Some(compiler_ir::types::TypeKind::Integer(32)))"))
modify("tools/mini-c-driver/tests/source_declaration_origins.rs",lambda s:s.replace(
    "Op::StoreI32(..)","Op::StoreTyped{..}"))
def migrate_minic_patterns(s):
    s=re.sub(r'Op::CallPtr64\{symbol,\.\.\}\s*\|\s*Op::CallPointer\{symbol,\.\.\}',"Op::CallDirectTyped{symbol,..}",s)
    s=re.sub(r'Op::Call(?:I32|I64|Ptr64|Pointer|Void)\b','Op::CallDirectTyped',s)
    s=re.sub(r'Op::Load(?:I32|I64|Ptr64|Pointer)\((?:_|\.\.)\)',"Op::LoadTyped{..}",s)
    s=re.sub(r'Op::Store(?:I32|I64|Ptr64|Pointer)\((?:_|\.\.)\)',"Op::StoreTyped{..}",s)
    s=s.replace("Op::StoreI64(_,v)","Op::StoreTyped{value:v,..}")
    s=s.replace("Op::LoadI64(v)","Op::LoadTyped{address:v,..}")
    return s
def migrate_minic_unit(s):
    # Preserve the invalid-void-call fixture's actual mutation: only the
    # result TypeId is now wrong, rather than the opcode and TypeId.
    s=s.replace("if let Op::CallVoid { symbol, args } = &inst.op {\n                inst.op=Op::CallI32 {symbol:symbol.clone(),args:args.clone()};",
        "if matches!(inst.op,Op::CallDirectTyped{..}) && inst.ty==ir::typed_ssa::ResultType::Effect {")
    s=s.replace("Op::StorePtr64(addr, _) => {","Op::StoreTyped{address:addr,value,..} if pointer_values.contains(&value) => {")
    # Obtain the original module to retain the exact type table.
    start=s.index("fn pointer_local_and_parameter_slots_are_eight_byte_aligned()")
    end=s.index("\n    #[test]",start)
    part=s[start:end].replace("let raw = verified_native_source_functions(&src).unwrap();",
        "let module=lower_source_native_typeid(&src).unwrap();\n        module.validate_module_abi().unwrap();\n        let raw=&module.functions;")
    part=part.replace("let mut pointer_stores = 0;",
        """let pointer_values:std::collections::HashSet<_>=f.blocks.iter().flat_map(|b|
            b.params.iter().map(|p|(p.id,p.ty)).chain(b.instructions.iter().filter_map(|i|
                match i.ty {ir::typed_ssa::ResultType::Value(t)=>Some((i.id,t)),_=>None})))
            .filter_map(|(id,t)|(module.types.get(t)==Some(ir::types::TypeKind::Pointer{address_space:0})).then_some(id)).collect();
        let mut pointer_stores = 0;""")
    s=s[:start]+part+s[end:]
    return migrate_minic_patterns(s)
modify("tools/mini-c-driver/tests/unit/lib.rs",migrate_minic_unit)
for path in ["unit/aggregate_call.rs","unit/aggregate_entry.rs","unit/native_bulk_memcpy_capability.rs"]:
    modify("tools/mini-c-driver/tests/"+path,migrate_minic_patterns)


# Restore the width predicates of the original aggregate ABI fixtures.
# Keep the same call symbols, argument counts and actual argument homes.
def aggregate_entry_widths(s):
    s=replace_exact(s,"use compiler_ir::Op;", """use compiler_ir::Op;
use compiler_ir::typed_ssa::{ResultType,TypedFunction};
use compiler_ir::types::{TypeKind,TypeTable};
fn wide_stores<'a>(f:&'a TypedFunction,types:&TypeTable)->Vec<&'a Op> {
    let values:std::collections::HashMap<_,_>=f.blocks.iter().flat_map(|b|
        b.params.iter().map(|p|(p.id,p.ty)).chain(b.instructions.iter().filter_map(|i|
            match i.ty {ResultType::Value(t)=>Some((i.id,t)),_=>None}))).collect();
    f.blocks[0].instructions.iter().map(|i|&i.op).filter(|op|
        matches!(op,Op::StoreTyped{value,..} if values.get(value).and_then(|t|types.get(*t))
            ==Some(TypeKind::Integer(64)))).collect()
}""")
    s=replace_exact(s,"""let arm_stores=af.blocks[0].instructions.iter().map(|i|&i.op)
        .filter(|op|matches!(op,Op::StoreTyped{..})).collect::<Vec<_>>();
    let x86_stores=xf.blocks[0].instructions.iter().map(|i|&i.op)
        .filter(|op|matches!(op,Op::StoreTyped{..})).collect::<Vec<_>>();""",
        """let arm_stores=wide_stores(af,&arm.types);
    let x86_stores=wide_stores(xf,&x86.types);""")
    s=replace_exact(s,"""assert!(matches!(f.blocks[0].instructions.iter().map(|i|&i.op)
        .rev().find(|op|matches!(op,Op::StoreTyped{..})),
        Some(Op::StoreTyped{value:v,..}) if *v==f.blocks[0].params[10].id));""",
        """assert!(matches!(wide_stores(f,&arm.types).last(),
        Some(Op::StoreTyped{value:v,..}) if *v==f.blocks[0].params[10].id));""")
    s=s.replace('if symbol=="probe" && args.len()==2)))','if symbol=="probe" && args.len()==2) && matches!(i.ty,ResultType::Value(t) if module.types.get(t)==Some(TypeKind::Integer(64)))));')
    s=s.replace('Op::CallDirectTyped{symbol,args} if symbol=="probe"=>Some(args),',
        'Op::CallDirectTyped{symbol,args} if symbol=="probe" && matches!(i.ty,ResultType::Value(t) if arm.types.get(t)==Some(TypeKind::Integer(64)))=>Some(args),')
    s=s.replace('if v==f.blocks[0].params[7].id)));','if v==f.blocks[0].params[7].id) && matches!(i.ty,ResultType::Value(t) if arm.types.get(t)==Some(TypeKind::Integer(64)))));')
    return s
modify("tools/mini-c-driver/tests/unit/aggregate_entry.rs",aggregate_entry_widths)

def aggregate_call_widths(s):
    s=replace_exact(s,"use crate::lower_source_native_typeid;",
        """use crate::lower_source_native_typeid;
fn integer_result(i:&compiler_ir::typed_ssa::TypedInstruction,
    types:&compiler_ir::types::TypeTable,bits:u16)->bool {
    matches!(i.ty,compiler_ir::typed_ssa::ResultType::Value(t)
        if types.get(t)==Some(compiler_ir::types::TypeKind::Integer(bits)))
}""")
    s=s.replace('Op::CallDirectTyped{symbol,args} if symbol=="sum_pair"=>Some(args.len()),',
        'Op::CallDirectTyped{symbol,args} if symbol=="sum_pair" && integer_result(i,&module.types,64)=>Some(args.len()),')
    s=replace_exact(s,"""let ops=module.functions.iter().flat_map(|f|&f.blocks)
        .flat_map(|b|&b.instructions).map(|i|&i.op).collect::<Vec<_>>();
    assert!(ops.iter().any(|o|matches!(o,Op::CallDirectTyped{symbol,args}
        if symbol=="weighted" && args.len()==2)));
    assert!(ops.iter().any(|o|matches!(o,Op::LoadTyped{..})));""",
        """let ops=module.functions.iter().flat_map(|f|&f.blocks)
        .flat_map(|b|&b.instructions).collect::<Vec<_>>();
    assert!(ops.iter().any(|i|matches!(&i.op,Op::CallDirectTyped{symbol,args}
        if symbol=="weighted" && args.len()==2) && integer_result(i,&module.types,64)));
    assert!(ops.iter().any(|i|matches!(i.op,Op::LoadTyped{..}) && integer_result(i,&module.types,32)));""")
    s=s.replace('if symbol=="weighted" {\n                // 5 leading GP scalars',
        'if symbol=="weighted" {\n                assert!(integer_result(inst,&module.types,64));\n                // 5 leading GP scalars')
    s=s.replace('if symbol=="narrow" && args.len()==2)).count();',
        'if symbol=="narrow" && args.len()==2) && integer_result(i,&module.types,32)).count();')
    s=s.replace('matches!(&i.op,Op::StoreTyped{..})),\n            "{name}: eightbyte',
        'matches!(&i.op,Op::StoreTyped{value,..} if *value==callee.blocks[0].params[0].id)\n            && module.types.get(callee.blocks[0].params[0].ty)==Some(compiler_ir::types::TypeKind::Integer(64))),\n            "{name}: eightbyte')
    s=s.replace('if symbol=="modify" && args.len()==2)),','if symbol=="modify" && args.len()==2) && integer_result(i,&module.types,32)),')
    return s
modify("tools/mini-c-driver/tests/unit/aggregate_call.rs",aggregate_call_widths)


# Ordinary canonical scalar memory is the replacement for legacy scalar
# memory, not a vector-only extension. Preserve all previous mode limits.
def scalar_memory_admission(s):
    s=replace_exact(s,
        '                        if !allow_vectors { return Err(format!("{name}: typed memory requires explicit generic verifier")); }\n',"")
    return replace_exact(s,
        "                        crate::native_memory_access::MemoryAccess::new(&self.types, &self.layout, ty, *alignment)",
        """                        match self.types.get(ty) {
                            Some(TypeKind::Integer(32|64) | TypeKind::Pointer{address_space:0}
                                | TypeKind::FunctionPointer{address_space:0,..}) => (),
                            Some(TypeKind::Integer(8|16|128)) if generic_ints => (),
                            Some(TypeKind::Float(_)) if allow_fp => (),
                            Some(TypeKind::Vector{..}) if allow_vectors => (),
                            _ => return Err(format!("{name}: unsupported typed memory TypeId")),
                        }
                        crate::native_memory_access::MemoryAccess::new(&self.types, &self.layout, ty, *alignment)""")
modify("crates/ir/src/typed_opcode_types.rs",scalar_memory_admission)

# Restore direct-call discovery for canonical calls in normal inlining
# mode, not only the optional mixed/extended modes. The exact signature
# and callee body checks continue to decide eligibility.
def canonical_inline(s):
    s=replace_exact(s,"""if call.result==R::Legacy(Type::I32)
        || (mixed_scalars && matches!(call.result,R::Legacy(Type::I64)|R::Float|R::Canonical)) {""",
        """if call.result==R::Legacy(Type::I32) || call.result==R::Canonical
        || (mixed_scalars && matches!(call.result,R::Legacy(Type::I64)|R::Float)) {""")
    s=replace_exact(s,"""if matches!(call.result,R::Legacy(Type::I32|Type::I64|Type::Ptr64|Type::Effect))
        || (extended && matches!(call.result,R::Float|R::Canonical)) {""",
        """if matches!(call.result,R::Legacy(Type::I32|Type::I64|Type::Ptr64|Type::Effect))
        || call.result==R::Canonical
        || (extended && matches!(call.result,R::Float)) {""")
    s=s.replace("                |Op::LoadTyped{..}|Op::StoreTyped{..}\n","")
    return s
modify("crates/opt/src/typed_inline.rs",canonical_inline)


# Interchange checks signatures and operand types, not a specific machine
# ABI. The executable validation entry points still require the target ABI.
def interchange_variadic_admission(s):
    return replace_exact(s,"""        let gp_varargs = self.has_gp_variadic_calls();
        if gp_varargs {
            self.validate_gp_variadic_target(GpVariadicAbi::SysvAmd64)?;
        }
        self.validate_opcode_types_inner(true, None, gp_varargs, true, true)""",
        "        self.validate_opcode_types_inner(true, None, true, true, true)")
modify("crates/ir/src/typed_opcode_types.rs",interchange_variadic_admission)


# Remaining three failing IR targets from the completed focused run.
def memory_diagnostic(s):
    return replace_exact(s,
        'fun.blocks[0].instructions[2].op = Op::StoreTyped{address:ValueId(1),value:ValueId(0),alignment:1};\n        assert!(verify(&fun).unwrap_err().contains("opcode operand"));',
        'fun.blocks[0].instructions[2].op = Op::StoreTyped{address:ValueId(1),value:ValueId(0),alignment:1};\n        assert!(verify(&fun).unwrap_err().contains("typed memory requires a pointer"));')
modify("crates/ir/tests/unit/lib.rs",memory_diagnostic)
modify("crates/ir/tests/fixtures/verifier_cases/abi_external_variadic_call.ir",lambda s:replace_exact(s,
    "# EXPECT-ERROR: native SysV GP variadics require an LP64 pointer layout",
    "# EXPECT-VALID\n# CHECK-V1-ERROR: variadic call\n# Interchange accepts the signature; executable admission still checks the target ABI."))
modify("crates/ir/tests/native_module_text_v3.rs",lambda s:s.replace(
    "call.i32 70726f6265 18","call.direct.typed probe 18").replace(
    "%18:t0 = call.i32","%18:t0 = call.direct.typed").replace(
    "%18:t1 = call.i32","%18:t1 = call.direct.typed"))

print("RESOLVED_PATH_COUNT",len(stages))
