#!/usr/bin/env bash
# Run after python3 tools/build_linux.py. Reuse its Rust dependencies and
# exercise the actual patched shader without a desktop or a video file.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
source_dir="${AUTOSTACK_ROOT:-$root/..}/auto-ui/crates/auto-ui-runtime/src/ui/mpv"
target="$root/target/ace/debug"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/crates/auto-ui-runtime/src/ui/mpv"
cp "$source_dir"/{present,widget}.rs "$work/crates/auto-ui-runtime/src/ui/mpv/"
cd "$work"
if ! git apply --check --reverse "$root/tools/ace-hdr.patch" 2>/dev/null; then
    git apply "$root/tools/ace-hdr.patch"
fi

# Keep the private VideoPresenter fields accessible and bring in only the
# transfer enum, its metadata classifier and its unit test from the widget.
cp crates/auto-ui-runtime/src/ui/mpv/present.rs suite.rs
awk '
    /^enum VideoTransfer / { print prev2; print prev; emit = 1 }
    /^impl VideoTargets / { emit = 0 }
    /^fn hdr_requires_both_a_known_transfer_and_bt2020_primaries\(/ { print "#[test]"; emit = 1; test = 1 }
    emit { print }
    test && /^}/ { exit }
    { prev2 = prev; prev = $0 }
    END { if (!test) exit 1 }
' crates/auto-ui-runtime/src/ui/mpv/widget.rs >> suite.rs
printf '\ninclude!(env!("HDR_PIXELS_RS"));\n' >> suite.rs
export HDR_PIXELS_RS="$root/tests/hdr_pixels.rs"

# Support both the per-crate and traditional Cargo artifact layouts.
shopt -s nullglob
args=(-L "dependency=$target/deps")
for dir in "$target"/build/*/*/out "$target"/build/*/out; do
    args+=(-L "dependency=$dir" -L "native=$dir")
done
for crate in iced_wgpu log naga; do
    newest=
    for file in "$target/build/$crate"/*/out/lib"$crate"-*.rlib "$target/deps"/lib"$crate"-*.rlib; do
        if [[ -z $newest || $file -nt $newest ]]; then newest=$file; fi
    done
    if [[ -z $newest ]]; then
        echo "Missing $crate. Build the ACE player with python3 tools/build_linux.py first." >&2
        exit 1
    fi
    args+=(--extern "$crate=$newest")
done
rustc --edition=2021 --test suite.rs "${args[@]}" -o suite
if [[ -z ${VK_DRIVER_FILES:-} && -e /usr/share/vulkan/icd.d/lvp_icd.json ]]; then
    export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json
fi
WGPU_BACKEND=vulkan ./suite --nocapture
