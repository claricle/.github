# .github
Organization-level community health files

## Shared actions

- `.github/actions/rb-sys-cross-gem` — the eiko* Rust/magnus native gems'
  cross-build composite action: rb-sys-dock on the rake-compiler-dock 1.13
  line (run-time dock version resolution) with the x64-mingw-ucrt binutils
  2.45 toolchain pin. Called through the leptris/.github
  `native-gem-release.yml` `build_action` input.

## Shared workflow templates

A `workflow_run` workflow cannot be a reusable `uses:` target, so these
templates are copied into each repository verbatim, adapting only the
`workflows:` list:

- `.github/workflows/rerun-capacity.yml` — auto-reruns capacity-cancelled
  jobs. GitHub cancels hosted-runner jobs whose runner is never acquired
  within ~15 minutes ("The job was not acquired by Runner of type hosted
  even after multiple attempts", in practice the macOS arm64 pool:
  `macos-15 / Ruby 4.1`, `macos-latest`, `verify-gems (darwin-arm)`); the
  job ends `cancelled` (with that failure-level check-run annotation) and
  the run ends `failure`. The workflow re-runs the run's failed jobs
  (`gh run rerun --failed`) only when EVERY non-success job carries the
  runner-capacity annotation, capped at run attempt 5, so genuine test
  failures and concurrency-cancelled superseded runs are left alone. Copy
  it to `<repo>/.github/workflows/rerun-capacity.yml` and set `workflows:`
  to the repo's PR-triggered workflow names.
