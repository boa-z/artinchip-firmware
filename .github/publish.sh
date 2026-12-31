#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
repo=boa-z/artinchip-firmware
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tag="firmware-build-$GITHUB_RUN_NUMBER-$GITHUB_RUN_ATTEMPT"
python3 -m artinchip_firmware.release stage "$work/assets" "$tag" "$GITHUB_SHA"

d133=d133cbs-qfn88-v1-2
d213=d213ecv-demo-v4-0
linux213=d213ecv-demo128-nand
linux33='d33x-demo-nand'
cd "$work/assets"
files=(*)
linux_tag=$(jq -er .linux_release release.json)
D133_REV=$(jq -er --arg target "$d133" '.builds[] | select(.target == $target).revision' release.json)
D213_REV=$(jq -er --arg target "$d213" '.builds[] | select(.target == $target).revision' release.json)
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Skipping a superseded build of $GITHUB_SHA"
    exit 0
fi

url="https://github.com/$repo"
assets="$url/releases/download/$tag"
cat > notes <<EOF
Download **one .img** for your board and OS and select it directly in AiBurn. These full images replace the installed system. All require **128 MiB SPI NAND**.

| Board | Memory | RT-Thread | Linux |
| --- | --- | --- | --- |
| D213ECV-DEMO-V4-0 | 128 MiB DDR3 | [RT-Thread IMG]($assets/$d213.img) | [Linux IMG]($assets/$linux213.img) |
| D133CBS-QFN88-V1-2 | D133CCS with 16 MiB PSRAM only | [RT-Thread IMG]($assets/$d133.img) | — |
| D33x Demo NAND | 256 MiB DDR3 | — | [Linux IMG]($assets/$linux33.img) |

**D213** uses different partition layouts for RT-Thread and Linux. Back up your data first. RT-Thread writes tinySPL, environment and OS. UART0 uses 115200 8N1. The optional filesystems are omitted. The separate ITBs are for inspection.
**D33x** also rewrites recovery. D213 Linux permits a development root login.

These builds passed offline flash planning. D213 RT-Thread reached MSH in QEMU with initialized DDR. Actual USB flashing and boot of the new builds remain unverified. The [board-tested D133 image]($url/releases/tag/d133-build-3-1) is available separately.

See [release.json]($assets/release.json) for source commits and image digests. Use [SHA256SUMS]($assets/SHA256SUMS) to verify downloads. For a single board, run \`sha256sum --ignore-missing -c SHA256SUMS\` with the selected image in the same directory.

[D213 BSP](https://github.com/boa-z/rt-thread/tree/$D213_REV/bsp/artinchip/$d213) · [D133 BSP](https://github.com/boa-z/rt-thread/tree/$D133_REV/bsp/artinchip/$d133) · [Linux builds](https://github.com/boa-z/artinchip-linux/releases/tag/$linux_tag) · [Packaging]($url/tree/$GITHUB_SHA) · [Build log]($url/actions/runs/$GITHUB_RUN_ID) · [Notices]($url/blob/$GITHUB_SHA/NOTICE)
EOF
gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --draft \
    --title "AiBurn · RT-Thread and Linux · build $GITHUB_RUN_NUMBER.$GITHUB_RUN_ATTEMPT" \
    --notes-file notes "${files[@]}"
gh release download "$tag" --repo "$repo" --dir download
for file in "${files[@]}"; do cmp "$file" "download/$file"; done
head=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
if [[ "$head" != "$GITHUB_SHA" ]]; then
    echo "Leaving superseded build $tag as a draft"
    exit 0
fi
gh release edit "$tag" --repo "$repo" --draft=false --latest
echo "[Verified AiBurn images]($url/releases/tag/$tag)" >> "$GITHUB_STEP_SUMMARY"
