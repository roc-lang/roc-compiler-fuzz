# Roc Compiler Fuzz

A github repo that attempts to continually fuzz the roc compiler.
Inspiration loosely take from TigerBeetle's [Rocket science of simulation testing talk](https://www.hytradboi.com/2025/c222d11a-6f4d-4211-a243-f5b7fafc8d79-rocket-science-of-simulation-testing). 

## How it works?

Roc Compiler Fuzz loads the latest roc commit every few hours and starts running our various fuzz targets.
After fuzzing for a while, failures are minimized, and the results are logged in [data.json](data.json).
These results are then deployed to https://roc-lang.github.io/roc-compiler-fuzz/.

This makes it easy for Roc developers to periodically check for fuzzing failures and improve the compiler.
Only the most recent failures are kepts around. Old bugs are forgotten until the fuzzer finds them again.

To help the fuzzer explore better, the fuzzing corpus is cached between runs.
This enables the fuzzer to basically pickup where it left off.

## Operations

The [fuzz workflow](.github/workflows/fuzz.yml) builds every fuzz target roc defines with the Zig version that roc's `build.zig.zon` declares as `minimum_zig_version`, so a Zig upgrade in roc does not break it. The deploy job uses this repository's own `minimum_zig_version`.

### Alerts

- **Failed scheduled run:** the `report-failure` job opens the issue "Scheduled fuzz run failing" in this repository, comments on it for every further failed run, and closes it after the next fully successful scheduled run.
- **Saturated target:** after fuzzing, `scripts/fuzz_triage.py triage` replays every minimized crash through the target's `repro-<target>` executable and groups them by signature (the normalized panic message and top compiler stack frames). If the smallest reproducing crash is at most `SATURATION_BYTES` (8) bytes, the run is *saturated*: most inputs probably crash the same way, so it explored little. A saturated scheduled run opens or updates "Fuzz target `<target>` is saturated" here; the target's next unsaturated run closes it. The run summary lists every signature, and the dashboard shows the distinct-crash count and a `saturated` badge.

### Filing findings on roc

`scripts/fuzz_triage.py file-issues` files each crash signature on roc-lang/roc with the repro command, the crash output and, for generator targets, the generated program. It is off by default. To turn it on:

1. Add the repository secret `ROC_ISSUES_TOKEN`: a fine-grained token (or GitHub App token) with **Issues: read and write** on roc-lang/roc. `GITHUB_TOKEN` cannot write to another repository.
2. Set the repository variable `FILE_ROC_ISSUES` to `true`.
3. Optionally set `MAX_ROC_ISSUES_PER_TARGET` (default `1`): the most issues one target's job files per run.

Each issue carries a `Fuzz signature: <hash>` line. A signature is not filed again while an issue carrying it is open, or once one was closed as not planned or as a duplicate; one closed as completed is filed again and linked as a possible regression. Only scheduled runs on `main` file issues. Set `FILE_ROC_ISSUES` to anything else to stop filing.
