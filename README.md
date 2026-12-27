# Compiler correctness validation

This repository runs independent regression and differential tests for [compiler](https://github.com/bingordo/compiler) and its frontends. Private source checkouts use the read-only deploy key configured as `CI_KEY`.

## Running validation

Use the [Actions tab](https://github.com/bingordo/compiler-ci/actions) to select a workflow and its supported inputs. Recurring regression workflows track current source revisions; use an explicit source ref for candidate validation or historical reproduction where supported.

| Area | Workflow |
|---|---|
| Core native correctness | [Compiler core](.github/workflows/verify-compiler-core-correctness.yml) |
| Native C differential tests | [Mini-C differential](.github/workflows/verify-mini-c-differential.yml) |
| Optimizer proofs | [Alive-lite](.github/workflows/verify-alive-lite.yml) |
| Generated C coverage | [Csmith](.github/workflows/verify-csmith-coverage.yml) |
| Mini-C reference backend | [Mini-C Cranelift](.github/workflows/mini-c-cranelift.yml) |
| EDG bridge | [EDG validation](.github/workflows/validate-edgcpp-rust.yml) |
| EDG reference differential | [YARPGen](.github/workflows/edg-yarpgen.yml) |
| Expression-rule generator | [Prebuilt generator verification](.github/workflows/test-expression-rule-generator.yml) |

Consult the workflow definitions for schedules, artifact requirements, timeouts and cache policies. Check the actual tested source SHA and job results; unsupported inputs, skipped tests and incomplete campaigns are not correctness passes.

## Maintenance

- [Heavy validation migration runbook](docs/heavy-validation-migration.md)
- [Historical workflow archive](ci/archive/README.md)
- [Compiler testing strategy](https://github.com/bingordo/compiler/blob/main/docs/Testing_Strategy.md)
- [Compiler build and CI guide](https://github.com/bingordo/compiler/blob/main/docs/Build.md)

Keep historical source-pinned campaigns out of recurring schedules. Preserve exact-source evidence, independent reference comparisons and failure reproducers.
