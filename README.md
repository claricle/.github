# .github
Organization-level community health files

## Shared actions

- `.github/actions/rb-sys-cross-gem` — the eiko* Rust/magnus native gems'
  cross-build composite action: rb-sys-dock on the rake-compiler-dock 1.13
  line (run-time dock version resolution) with the x64-mingw-ucrt binutils
  2.45 toolchain pin. Called through the leptris/.github
  `native-gem-release.yml` `build_action` input.
- `.github/actions/release-provenance` — stages a release's built artifacts
  flat, writes a `SHA256SUMS` manifest of them, generates SLSA build
  provenance for every artifact and the manifest with
  `actions/attest-build-provenance`, and stages the Sigstore bundle as
  `provenance.sigstore.json`. Called by the eiko gem release workflows
  after the build and before the gem push, so an unattested build never
  publishes. The calling job needs `permissions: { id-token: write,
  attestations: write }`; pass the built files as `artifacts` (paths or
  globs, e.g. `pkg/*.gem`).
- `.github/actions/release-attach` — creates the GitHub release for a tag
  when it has none (creating the tag at `commit` when the tag is also
  missing) and uploads every file in `directory` as release assets,
  replacing same-named assets (`--clobber`, so re-dispatches are
  idempotent). Called by the release workflows after the gem push with the
  `release-provenance` staging directory, so the release carries the gems,
  `SHA256SUMS` and `provenance.sigstore.json`. The calling job needs
  `permissions: { contents: write }`.

Pin both actions to the same claricle/.github commit (never `@main`).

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

- `.github/scripts/verify_release_provenance` — verifies a published gem
  release from its GitHub release assets: downloads `*.gem`, `SHA256SUMS`
  and `provenance.sigstore.json` from the tag's release, checks every
  manifest entry against its SHA-256 digest (and that the release carries
  nothing unlisted), and verifies the SLSA build provenance for the
  manifest and each gem with `gh attestation verify`, pinning the signer
  workflow to the repository's release workflow. Run it from a gem
  checkout (defaults: origin repo, latest release):

  ```sh
  script/verify_release_provenance            # latest release
  script/verify_release_provenance v0.2.0     # a specific tag (--tag v0.2.0)
  script/verify_release_provenance --gem eikogram-emf-0.2.0.gem
  ```

  Copied verbatim to `<repo>/script/verify_release_provenance` (the gem
  repository's `script/` directory); the file header names this canonical
  source.
