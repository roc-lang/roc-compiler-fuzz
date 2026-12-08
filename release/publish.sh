#!/usr/bin/env bash
set -euo pipefail
asset="roc-fuzzers-${ROC_SHA:?missing Roc revision}-x86_64-linux-musl.tar.zst"
notes="ReleaseSafe and Debug fuzzers and matching standalone replay tools for [Roc commit $ROC_SHA](https://github.com/roc-lang/roc/commit/$ROC_SHA).

Extract the .tar.zst asset, enter the roc-fuzzers directory, and run \`./run.sh parse\`.
See README.md in the archive for host setup, target selection, and how to report a compiler bug."

# Listing releases distinguishes an absent tag from a failed API request.
tags=$(gh api --paginate 'repos/{owner}/{repo}/releases' --jq '.[].tag_name')
if grep -Fxq latest <<< "$tags"; then
    assets=$(gh release view latest --json assets --jq '.assets[].name | select(startswith("roc-fuzzers-") and endswith("-x86_64-linux-musl.tar.zst"))')
    body=$(gh release view latest --json body,isDraft --jq 'select(.isDraft == false) | .body')
    exists=true
else
    assets=''
    body=''
    exists=false
fi

case "${1:?expected check or upload}" in
    check)
        if [[ $assets == "$asset" && $body == *"$ROC_SHA"* ]]; then
            echo 'current=true' >> "$GITHUB_OUTPUT"
        fi
        ;;
    upload)
        if [[ $exists == false ]]; then
            gh release create latest "$asset" --title 'Latest Roc fuzzers' --notes "$notes" --latest
        else
            gh release upload latest "$asset" --clobber
            gh release edit latest --draft=false --notes "$notes" --latest
            # Only retire older archives after the replacement is available.
            while IFS= read -r old; do
                if [[ $old == roc-fuzzers-*-x86_64-linux-musl.tar.zst && $old != "$asset" ]]; then
                    gh release delete-asset latest "$old" --yes
                fi
            done <<< "$assets"
        fi
        ;;
    *) exit 2 ;;
esac
