#!/bin/bash
# Vulkan check of the picked occlusion accumulation (athei/mesa deb84a541, opt-in NPS5_KK_OCCLUSION_ACCUMULATE=1): one precise
# occlusion query across a render pass that KosmicKrisp splits into several Metal render encoders (each tessellated draw runs its
# vertex/control stages as compute, which ends the render encoder). Two tessellated draws of 16 rects (16x16 px each) pass
# 2 x 4096 samples; the query must report 8192.
#   run.sh <kosmickrisp icd json> [build dir]         (needs Homebrew glslang, vulkan-loader, vulkan-headers; uses ../tess shaders)
# Exit 0 = the count matches. OCC_ACCUMULATE=0 runs without the switch (expected: the last encoder's 4096 only, exit 1).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ICD="$1"; OUT="${2:-${TMPDIR:-/tmp}/kk-occlusion-test}"
BREW="${HOMEBREW_PREFIX:-/opt/homebrew}"
mkdir -p "$OUT"
for f in rt.vert rt.tesc rt.tese rt.frag; do
  glslangValidator --quiet -V --target-env vulkan1.3 "$HERE/../tess/$f" -o "$OUT/$f.spv"
done
cc -O1 -Wall -I"$BREW/include" "$HERE/vkocclusion.c" -L"$BREW/lib" -lvulkan -Wl,-rpath,"$BREW/lib" -o "$OUT/vkocclusion"
cd "$OUT"
NPS5_KK_TESS_EXACT_GRIDS=1 NPS5_KK_OCCLUSION_ACCUMULATE="${OCC_ACCUMULATE:-1}" VK_DRIVER_FILES="$ICD" VK_ICD_FILENAMES="$ICD" ./vkocclusion
