#!/usr/bin/env bash
set -euo pipefail

printf '%s\n' 'deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://deb.debian.org/debian trixie-backports main' \
    > /etc/apt/sources.list.d/aosstudio-backports.list
apt-get update
apt-get install --yes --no-install-recommends \
    bc bindgen binutils bison build-essential busybox-static clang-21/trixie-backports cpio \
    flex kmod libclang1-21/trixie-backports libdw-dev libelf-dev libssl-dev \
    lld-21/trixie-backports llvm-21/trixie-backports lz4 pahole qemu-system-x86 rsync xz-utils zstd
