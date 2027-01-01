#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
repo=boa-z/artinchip-firmware
case "$AICFW_OS" in
    rtthread) title=RT-Thread ;;
    linux) title=Linux ;;
    *) echo "Unknown firmware OS" >&2; exit 2 ;;
esac
# A newer push for the other OS does not invalidate this release.
release_state() {
    git fetch --quiet --no-tags origin refs/heads/main || return 1
    python3 "$GITHUB_WORKSPACE/.github/systems.py" --current "$AICFW_OS" "$GITHUB_SHA" FETCH_HEAD
}

cd release/assets
sha256sum -c SHA256SUMS
tag=$(jq -er --arg os "$AICFW_OS" --arg commit "$GITHUB_SHA" \
    'select(.os == $os and .commit == $commit and all(.builds[]; .os == $os)) | .tag' release.json)
[[ "$tag" == "$AICFW_OS-build-$GITHUB_RUN_NUMBER-"* ]]
files=(*)
state=$(release_state)
if [[ "$state" != current ]]; then
    echo "Skipping a superseded build of $GITHUB_SHA"
    exit 0
fi

url="https://github.com/$repo"
gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --draft \
    --title "AiBurn · $title · $tag" \
    --notes-file ../notes.md "${files[@]}"
gh release download "$tag" --repo "$repo" --dir download
for file in "${files[@]}"; do cmp "$file" "download/$file"; done
state=$(release_state)
if [[ "$state" != current ]]; then
    echo "Leaving superseded build $tag as a draft"
    exit 0
fi
gh release edit "$tag" --repo "$repo" --draft=false --latest=false
echo "[Verified AiBurn images]($url/releases/tag/$tag)" >> "$GITHUB_STEP_SUMMARY"
