# Expensive compiler validation

Keep GitHub-hosted execution in the private `bingordo/compiler` repository
to a minimum. Run independent source-build validation here against exact
compiler commits; retain bounded timeouts, provenance, and correctness checks.
Trusted long regressions in the compiler repository use its registered HSW
runners. Do not target HSW from compiler-ci.

## Source-build runbooks

### Driver native ABI

Use [verify-driver-native.yml](../.github/workflows/verify-driver-native.yml).
The daily schedule checks compiler main; dispatch with `expected_source_sha`
to check a particular revision. The job checks out that SHA, builds and runs
the native driver ABI suite, and caches successful exact-source results.
The source-build suite passed in
[run 47942705522](https://github.com/bingordo/compiler-ci/actions/runs/47942705522).

### Alive-lite optimizer proofs

Use [verify-alive-lite.yml](../.github/workflows/verify-alive-lite.yml).
Dispatch with `source_ref` set to the desired commit (default main).
Use `force_recheck=true` to repeat a previously successful proof suite.
The workflow compiles the proof harness directly, checks the concrete and
solver proof inventory, and caches only successful exact-source validation.
Inspect the proof job and its evidence; a successful build alone does not
establish proof correctness. On failure, retain diagnostics and reproducers.

As of December 8, 2026, the source build passed but strict Clippy prevented
proof execution in [run 48158354557](https://github.com/bingordo/compiler-ci/actions/runs/48158354557).
Do not treat this as a passing proof run.

Both old source-side driver-native and Alive-lite binary publishers were
removed by [compiler PR #4586](https://github.com/bingordo/compiler/pull/4586).
Do not recreate or dispatch those publishers. Existing historical distribution
artifacts are not required by either source-build workflow.

### Mini-C GCC differential

Use [verify-mini-c-differential.yml](../.github/workflows/verify-mini-c-differential.yml).
Dispatch with `source_ref` set to the exact compiler SHA and `seed_count=6`
for the standard bounded generated cohort. `abi_only` is for focused manual
validation, not a replacement for the comprehensive run. The daily schedule
checks main and can reuse an exact successful source/workflow receipt.
The workflow builds the pinned Mini-C driver from source, then runs native
ABI and GCC differential oracles. Inspect all applicable jobs and logs.

### Csmith

[verify-csmith-coverage.yml](../.github/workflows/verify-csmith-coverage.yml)
builds the exact compiler main revision used by its harness directly, with
the pinned public Mini-C dependency. The migration
[PR #2941](https://github.com/bingordo/compiler-ci/pull/2941) merged after
[run 48209142467](https://github.com/bingordo/compiler-ci/actions/runs/48209142467)
passed all 16 native cases with matching GCC and Clang references, zero
wrong-code results and zero crashes. The old binary publisher is no longer
needed by this consumer; retirement is tracked in
[compiler PR #4596](https://github.com/bingordo/compiler/pull/4596).
The scheduled campaign runs every four hours; report exact compiler and
frontend SHAs, executable checksum, original source hashes, accepted native
cases, failures and seed windows. A stale source or zero native acceptance
is not current-main correctness evidence.

### Expression-rule generator and historical benchmark bundles

[test-expression-rule-generator.yml](../.github/workflows/test-expression-rule-generator.yml)
still verifies published generated artifacts and the standalone executable.
Retain its publisher until a compatible, tested replacement exists. Other
historical distribution-branch consumers must be audited independently;
the retired driver and Alive-lite publishers do not remove their artifacts.

## Runner-time discipline

- Prefer exact-source builds in compiler-ci for independent validation and
  avoid redundant private-repository publishing.
- Use the existing read-only `CI_KEY` for private compiler checkout.
  Do not copy private frontend deploy keys into compiler-ci.
- Retain timeouts, concurrency controls, deterministic seeds, checksums
  where consuming artifacts, and successful exact-input cache receipts.
- Verify the tested compiler SHA and actual completed regression results;
  a skipped, cancelled, missing or failed gate is not a pass.
- Report billable GitHub-hosted minutes separately from self-hosted time
  and queue time. Do not reduce regression coverage to save minutes.
