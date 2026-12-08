#!/usr/bin/env bash
# Run from the workflow checkout after downloading the matrix artifacts.
set -euo pipefail
: "${ROC_SHA:?missing Roc revision}"
[[ $(git -C roc rev-parse HEAD) == "$ROC_SHA" ]]

bundle=roc-fuzzers
mkdir "$bundle"
mkdir "$bundle/bin" "$bundle/corpus" "$bundle/seed"
printf '\0' > "$bundle/seed/0"

targets=$(jq -er '.[].name' release/targets.json)
for target in $targets; do
    cp -R "roc/test/fuzzing/corpus/$target" "$bundle/corpus/"
    for suffix in '' -debug; do
        lane="$target$suffix"
        artifact="artifacts/$ROC_SHA-fuzz-$lane"
        install -m755 "$artifact/fuzz-$lane" "$artifact/repro-$lane" "$bundle/bin/"
    done
done

for tool in afl-fuzz afl-tmin afl-showmap afl-analyze afl-cmin afl-whatsup afl-system-config; do
    install -m755 "artifacts/$ROC_SHA-afl-tools/$tool" "$bundle/bin/"
done
cp roc/src/parse/roc.dict "$bundle/"
cp release/README.md "$bundle/"
echo "$ROC_SHA" > "$bundle/ROC_COMMIT"
install -m755 release/run.sh "$bundle/"
tar -cf - "$bundle" | zstd -T0 -o "roc-fuzzers-$ROC_SHA-x86_64-linux-musl.tar.zst"
