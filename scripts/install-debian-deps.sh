#!/usr/bin/env bash
set -euo pipefail

case ${GUEST_ARCH:-x86_64} in
    x86_64) qemu='qemu-system-x86' ;;
    arm64) qemu='qemu-system-arm' ;;
    *) printf 'Unsupported guest architecture: %s\n' "$GUEST_ARCH" >&2; exit 1 ;;
esac

printf '%s\n' 'deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://deb.debian.org/debian trixie-backports main' \
    > /etc/apt/sources.list.d/aosstudio-backports.list
apt-get update
apt-get install --yes --no-install-recommends \
    bc bindgen binutils bison build-essential busybox-static clang-21/trixie-backports cpio \
    flex kmod libclang1-21/trixie-backports libdw-dev libelf-dev libssl-dev \
    lld-21/trixie-backports llvm-21/trixie-backports lz4 pahole "$qemu" rsync xz-utils zstd
