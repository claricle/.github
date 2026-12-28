# .github
Organization-level community health files

## Shared actions

- `.github/actions/rb-sys-cross-gem` — the eiko* Rust/magnus native gems'
  cross-build composite action: rb-sys-dock on the rake-compiler-dock 1.13
  line (run-time dock version resolution) with the x64-mingw-ucrt binutils
  2.45 toolchain pin. Called through the leptris/.github
  `native-gem-release.yml` `build_action` input.
