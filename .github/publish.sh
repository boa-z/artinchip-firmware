#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
repo=boa-z/artinchip-firmware
case "$AICFW_OS" in
    rtthread) title=RT-Thread ;;
    linux) title=Linux ;;
    *) echo "Unknown firmware OS" >&2; exit 2 ;;
esac
cd release/assets
sha256sum -c SHA256SUMS
tag=$(jq -er --arg os "$AICFW_OS" --arg commit "$GITHUB_SHA" \
    'select(.os == $os and .commit == $commit and all(.builds[]; .os == $os)) | .tag' release.json)
[[ "$tag" == "$AICFW_OS-build-$GITHUB_RUN_NUMBER-"* ]]
files=(*)
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Skipping a superseded build of $GITHUB_SHA"
    exit 0
fi

url="https://github.com/$repo"
gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --draft \
    --title "AiBurn · $title · $tag" \
    --notes-file ../notes.md "${files[@]}"
gh release download "$tag" --repo "$repo" --dir download
for file in "${files[@]}"; do cmp "$file" "download/$file"; done
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Leaving superseded build $tag as a draft"
    exit 0
fi
gh release edit "$tag" --repo "$repo" --draft=false --latest=false
echo "[Verified AiBurn images]($url/releases/tag/$tag)" >> "$GITHUB_STEP_SUMMARY"
