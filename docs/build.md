# Build the Goldfish guest kernel

Build on Linux x86-64 in the same digest-pinned Debian 13 `trixie-slim` image as AOSStudio JDK. Install the host tools as root in a clean container. The dependency script uses Clang and LLVM 21 from Debian Backports. The source lock selects the upstream Rust 1.93.1 compiler, standard library and library sources.

```sh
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

The source cache and build work directories go under disk-backed `out/`. The source lock pins commit and tree IDs. The build applies the recorded upstream fix, merges the Goldfish configuration fragments into `gki_defconfig`, and builds all selected modules against the resulting kernel and symbol table.

The common kernel commit's timestamp sets the Kbuild timestamp. The build remaps temporary paths in C, assembly, and Rust and leaves the signing-key path empty to avoid generating a different embedded certificate each time. Module signature verification support remains enabled, and the selected modules are shipped unsigned. The archive normalizes timestamps, ownership, and file modes. [Kernel reproducible build documentation](https://docs.kernel.org/kbuild/reproducible-builds.html)

The archive is `out/dist/aosstudio-guest-kernel-6.12.96-x86_64.tar.gz`. Nightly publishes it under the same filename. Extract its `prebuilts/qemu-kernel/x86_64/6.12/` subtree into the system-image checkout at the matching path. It contains the kernel image and the GKI and Goldfish module groups. The package also contains the kernel configuration, symbol versions, build patch, and licenses. To recreate the corresponding sources, use the source repository revision linked from the release and run the build commands above. The lock at that revision records the upstream URLs and exact source commits. [Source lock](../locks/inputs.json)

Verification checks that the packaged modules match the selected inventory and kernel release, satisfy module dependencies, and agree with the kernel's extended Rust Binder symbol versions. The QEMU fixture checks a read-only Virtio disk, Rust Binder, BinderFS, Virtio Media, VKMS, the Goldfish driver registrations, and V4L2 loopback. The boot uses KVM when `/dev/kvm` is accessible and QEMU's software accelerator otherwise. The console is written to `out/boot.log`.
