# Build the Goldfish guest kernel

Build both guest architectures on Linux x86-64 in the same digest-pinned Debian 13 `trixie-slim` image as AOSStudio JDK. Install the host tools as root in a clean container. Set `GUEST_ARCH` to `x86_64` or `arm64` before installing dependencies. The default is `x86_64`. The dependency script uses Clang and LLVM 21 from Debian Backports. The source lock selects the upstream Rust 1.93.1 compiler, standard library and library sources.

```sh
export GUEST_ARCH=arm64
apt-get update
apt-get install --yes --no-install-recommends ca-certificates curl git make patch python3 util-linux
git submodule update --init
bash scripts/install-debian-deps.sh
```

Run the build and verification from the repository root.

```sh
make fetch
make build BUILD_JOBS=8
make verify
```

The source cache and build work directories go under disk-backed `out/`. The source lock pins commit and tree IDs. The build applies the recorded upstream fixes, merges the Goldfish configuration fragments into `gki_defconfig`, and builds all selected modules against the resulting kernel and symbol table. The ARM64 build uses the upstream AArch64 fragment and the 4 KiB configuration for the standard `sdk_phone64_arm64` product. It also backports the Gunyah probe fix for virtual machines without a secure monitor. [LineageOS ARM64 board configuration](https://github.com/LineageOS/android_device_generic_goldfish/blob/c97eaa102f9594e1cc548279450854cf2039ee19/board/kernel/arm64.mk) · [Upstream Gunyah fix](https://android.googlesource.com/kernel/common/+/ac00bb7f3d56300dfacef8cebb63b398ab307818)

The common kernel commit's timestamp sets the Kbuild timestamp. The build remaps temporary paths in C, assembly, and Rust and leaves the signing-key path empty to avoid generating a different embedded certificate each time. Module signature verification support remains enabled, and the selected modules are shipped unsigned. The archive normalizes timestamps, ownership, and file modes. [Kernel reproducible build documentation](https://docs.kernel.org/kbuild/reproducible-builds.html)

The archive is `out/dist/aosstudio-guest-kernel-6.12.96-<guest-arch>.tar.gz`. Nightly publishes it under the same filename. Extract its `prebuilts/qemu-kernel/<guest-arch>/6.12/` subtree into the system-image checkout at the matching path. It contains `kernel-6.12` for x86-64 or `kernel-6.12-gz` for ARM64, with the corresponding GKI and Goldfish module groups. The package also contains the kernel configuration, symbol versions, build patch, and licenses. To recreate the corresponding sources, use the source repository revision linked from the release and run the build commands above. The lock at that revision records the upstream URLs and exact source commits. [Source lock](../locks/inputs.json)

Verification checks that the packaged modules match the selected inventory and kernel release, satisfy module dependencies, and agree with the kernel's extended Rust Binder symbol versions. The QEMU fixture checks a read-only Virtio disk, Rust Binder, BinderFS, Virtio Media, VKMS, the Goldfish driver registrations, and V4L2 loopback. ARM64 uses the locked Debian ARM64 BusyBox package for the guest fixture. The boot uses KVM when the host matches the guest architecture and `/dev/kvm` is accessible. An x86-64 host uses QEMU's software accelerator for ARM64. The console is written to `out/boot-<guest-arch>.log`.

## Versioned releases

Run **Release** on `main` with a positive `build_revision` starting at `1`. It checks the Nightly source lock, kernel versions, guest images, manifest checksums, build files and patches. It publishes both guest archives unchanged under `v<version>-<build_revision>` with links to the corresponding source lock and build instructions. For changed sources or binaries, refresh both Nightly archives with **Build** and use a new revision.
