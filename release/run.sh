#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
lane=${1:-}
if [[ $# != 1 || $lane == */* || ! -x bin/fuzz-$lane ]]; then
    echo "Usage: ./run.sh TARGET[-debug]" >&2
    for binary in bin/fuzz-*; do
        echo "  ${binary#bin/fuzz-}" >&2
    done
    [[ $lane != --help ]] || exit 0
    exit 2
fi

target=${lane%-debug}
export AFL_MAP_SIZE=131072 AFL_INPUT_LEN_MAX=16384 AFL_TESTCACHE_SIZE=500
export AFL_IGNORE_SEED_PROBLEMS=1 AFL_FAST_CAL=1 AFL_AUTORESUME=1
export AFL_PATH="$PWD/bin"

case "$target" in
    tokenize|parse|canonicalize)
        args=(-i "corpus/$target" -x roc.dict -t 1000+)
        ;;
    *)
        args=(-i seed -t 480000+)
        ;;
esac
exec bin/afl-fuzz "${args[@]}" -o "out-$lane" -m 3500 -p explore -- "bin/fuzz-$lane"
