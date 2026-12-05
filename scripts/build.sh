#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
umask 022
build=$(mktemp -d "$root/out/build.XXXXXXXX")
printf 'Work directory: %s\n' "$build"
python=${PYTHON:-python3}
jobs=${BUILD_JOBS:-8}
arch=$("$python" scripts/inputs.py --target)
mkdir -p "$build/tmp" "$build/kernel"
export TMPDIR="$build/tmp" LC_ALL=C TZ=UTC
export KBUILD_BUILD_USER=aosstudio KBUILD_BUILD_HOST=builder
SOURCE_DATE_EPOCH=$("$python" scripts/inputs.py --source-epoch)
KBUILD_BUILD_TIMESTAMP=$(date --utc --date="@$SOURCE_DATE_EPOCH" '+%F %T UTC')
export SOURCE_DATE_EPOCH KBUILD_BUILD_TIMESTAMP
export KBUILD_BUILD_VERSION=1
export LIBCLANG_PATH=/usr/lib/llvm-21/lib

"$python" scripts/inputs.py --stage "$build/source"
rust_version=$("$python" scripts/inputs.py --rust-version)
for archive in "rustc-$rust_version-x86_64-unknown-linux-gnu" \
    "rust-std-$rust_version-x86_64-unknown-linux-gnu" "rust-src-$rust_version"; do
    tar -xJf "$root/out/inputs/$archive.tar.xz" -C "$build"
    bash "$build/$archive/install.sh" --prefix="$build/rust" --disable-ldconfig >/dev/null
done
source="$build/source/common"
virtual="$build/source/virtual-device"
out="$build/kernel"
patch --batch --forward --fuzz=0 -p1 -d "$source" \
    < patches/gendwarfksyms-skip-files-with-no-exports.patch
patch --batch --forward --fuzz=0 -p1 -d "$source" \
    < patches/disable-gnu-build-id.patch
patch --batch --forward --fuzz=0 -p1 -d "$source" \
    < patches/relink-modules-before-btf.patch
if [[ $arch == arm64 ]]; then
    patch --batch --forward --fuzz=0 -p1 -d "$source" \
        < patches/arm64/gunyah-use-smccc-conduit.patch
fi

kmake=(make --no-print-directory -C "$source" O="$out" ARCH="$arch" LLVM=-21 LOCALVERSION=-aosstudio
    "RUSTC=$build/rust/bin/rustc" "HOSTRUSTC=$build/rust/bin/rustc" BINDGEN=/usr/bin/bindgen
    "KCFLAGS=-ffile-prefix-map=$build=/build" "KAFLAGS=-ffile-prefix-map=$build=/build"
    "KRUSTFLAGS=--remap-path-prefix=$build=/build")
"${kmake[@]}" rustavailable
"${kmake[@]}" gki_defconfig
fragments=("$virtual/virtual_device_core.fragment" "$virtual/virtual_device.fragment")
image=bzImage
if [[ $arch == arm64 ]]; then
    fragments+=("$virtual/aarch64.fragment")
    image=Image.gz
fi
"$source/scripts/kconfig/merge_config.sh" -m -O "$out" "$out/.config" "${fragments[@]}"
# Keep signature verification and omit the automatically generated key.
"$source/scripts/config" --file "$out/.config" --set-str MODULE_SIG_KEY "" --disable MODULE_SIG_ALL
if [[ $arch == arm64 ]]; then
    "$source/scripts/config" --file "$out/.config" --module TLS
fi
"${kmake[@]}" olddefconfig
for option in RUST=y DEBUG_INFO_BTF=y DEBUG_INFO_BTF_MODULES=y ANDROID_BINDER_IPC_RUST=m MODVERSIONS=y MODULE_SIG=y 'MODULE_SIG_KEY=""'; do
    grep -Fx "CONFIG_$option" "$out/.config"
done
if [[ $arch == arm64 ]]; then
    grep -Fx 'CONFIG_ARM64_4K_PAGES=y' "$out/.config"
    grep -Fx 'CONFIG_TLS=m' "$out/.config"
else
    grep -Fx '# CONFIG_TLS is not set' "$out/.config"
fi
grep -Fx '# CONFIG_MODULE_SIG_ALL is not set' "$out/.config"

"${kmake[@]}" -j "$jobs" "$image" modules

extensions="$build/extensions"
mkdir -p "$extensions/goldfish"
cp -a "$virtual/vkms" "$extensions/"
cp -a "$build/source/virtio-media/driver" "$extensions/virtio-media"
cp -a "$virtual/uapi" "$extensions/goldfish/"
cp "$virtual"/goldfish_drivers/{defconfig_test.h,goldfish_address_space.c,goldfish_pipe.c,goldfish_sync.c} \
    "$virtual"/v4l2loopback/{v4l2loopback.c,v4l2loopback.h,v4l2loopback_formats.h} "$extensions/goldfish/"
cp "$root/builders/virtio-media.Kbuild" "$extensions/virtio-media/Kbuild"
cp "$root/builders/goldfish.Kbuild" "$extensions/goldfish/Kbuild"
"${kmake[@]}" -j "$jobs" M="$extensions/virtio-media" modules
"${kmake[@]}" -j "$jobs" M="$extensions/vkms" CONFIG_DRM_VKMS=m modules
"${kmake[@]}" -j "$jobs" M="$extensions/goldfish" modules

"$python" scripts/package.py "$build"
