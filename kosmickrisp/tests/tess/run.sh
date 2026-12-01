#!/bin/bash
# Pixel test of patch 0046 (NPS5_KK_TESS_EXACT_GRIDS): instanced rect lists through the tessellation emulation in seven draw
# forms (direct, indexed, indirect, indirect indexed, one instance, index count 4 with 3-point patches), compared with a CPU reference.
#   run.sh <kosmickrisp icd json> [build dir]         (needs Homebrew glslang, vulkan-loader, vulkan-headers)
# Exit 0 = every form matches. Without NPS5_KK_TESS_EXACT_GRIDS=1 the indirect and count-4 forms are expected to mismatch;
# set TESS_EXACT=0 to see that. PPM dumps land in the build dir.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ICD="$1"; OUT="${2:-${TMPDIR:-/tmp}/kk-tess-test}"
BREW="${HOMEBREW_PREFIX:-/opt/homebrew}"
mkdir -p "$OUT"
for f in rt.vert rt.tesc rt.tese rt.frag; do
  glslangValidator --quiet -V --target-env vulkan1.3 "$HERE/$f" -o "$OUT/$f.spv"
done
cc -O1 -Wall -I"$BREW/include" "$HERE/vkrecttess.c" -L"$BREW/lib" -lvulkan -Wl,-rpath,"$BREW/lib" -o "$OUT/vkrecttess"
cd "$OUT"
NPS5_KK_TESS_EXACT_GRIDS="${TESS_EXACT:-1}" VK_DRIVER_FILES="$ICD" VK_ICD_FILENAMES="$ICD" ./vkrecttess "$OUT/tess"
