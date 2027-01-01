#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
repo=boa-z/artinchip-firmware
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tag="firmware-build-$GITHUB_RUN_NUMBER-$GITHUB_RUN_ATTEMPT"
python3 -m artinchip_firmware.release stage "$work/assets" "$tag" "$GITHUB_SHA"

python3 -m artinchip_firmware.release notes "$work/assets/release.json" "$GITHUB_RUN_ID" > "$work/notes"
cd "$work/assets"
files=(*)
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Skipping a superseded build of $GITHUB_SHA"
    exit 0
fi

url="https://github.com/$repo"
gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --draft \
    --title "AiBurn · RT-Thread and Linux · build $GITHUB_RUN_NUMBER.$GITHUB_RUN_ATTEMPT" \
    --notes-file "$work/notes" "${files[@]}"
gh release download "$tag" --repo "$repo" --dir download
for file in "${files[@]}"; do cmp "$file" "download/$file"; done
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Leaving superseded build $tag as a draft"
    exit 0
fi
gh release edit "$tag" --repo "$repo" --draft=false --latest
echo "[Verified AiBurn images]($url/releases/tag/$tag)" >> "$GITHUB_STEP_SUMMARY"
