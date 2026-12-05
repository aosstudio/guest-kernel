"""Verify the board package and boot a small isolated Goldfish module fixture."""

from gzip import GzipFile
import json
import os
from pathlib import Path
import platform
from shutil import copyfile, which
from struct import iter_unpack
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from build_common.fetch import fetch_verified, sha256_file

from inputs import CACHE, ROOT, Lock, package_name, read_lock
from package import OUT, kernel_filename

EARLY_MODULES = (
    "virtio_dma_buf.ko",
    "virtio-rng.ko",
    "virtio_blk.ko",
    "virtio_console.ko",
    "virtio_pci_modern_dev.ko",
    "virtio_pci_legacy_dev.ko",
    "virtio_pci.ko",
    "vmw_vsock_virtio_transport.ko",
)
DEVICE_MODULES = (
    "virtio-media.ko",
    "vkms.ko",
    "goldfish_address_space.ko",
    "goldfish_pipe.ko",
    "goldfish_sync.ko",
    "v4l2loopback.ko",
)


def module_name(name: str) -> str:
    return Path(name).stem.replace("-", "_")


def verify_modules(tree: Path, board: Path, lock: Lock, release: str) -> None:
    arm64 = lock["target"] == "arm64"
    image = board / kernel_filename(lock)
    with GzipFile(image, "rb") if arm64 else image.open("rb") as stream:
        stream.seek(0x38 if arm64 else 0x202)
        assert stream.read(4) == (b"ARM\x64" if arm64 else b"HdrS"), image
    installed = list(board.glob("*/*.ko"))
    actual = {
        category: sorted(path.name for path in board.joinpath(category).glob("*.ko"))
        for category in lock["modules"]
    }
    assert actual == lock["modules"]
    providers = {module_name(module.name) for module in installed}
    builtin = (tree / "metadata/modules.builtin").read_text().splitlines()
    providers.update(module_name(name) for name in builtin)
    for module in installed:
        with module.open("rb") as stream:
            header = stream.read(20)
        machine = b"\xb7\x00" if arm64 else b"\x3e\x00"
        assert header.startswith(b"\x7fELF\x02\x01") and header[18:] == machine, module
        release_info = subprocess.check_output(
            ["modinfo", "-F", "vermagic", module], text=True
        ).split()
        assert release_info[0] == release, module
        depends = subprocess.check_output(
            ["modinfo", "-F", "depends", module], text=True
        ).strip()
        missing = {module_name(item) for item in depends.split(",") if item} - providers
        if missing:
            raise ValueError(
                f"{module.name} requires unavailable modules: {sorted(missing)}"
            )


def verify_rust_versions(tree: Path, module: Path, work: Path, lock: Lock) -> None:
    crcs = work / "rust-version-crcs"
    names = work / "rust-version-names"
    subprocess.run(
        [
            "llvm-objcopy-21" if lock["target"] == "arm64" else "objcopy",
            "--dump-section",
            f"__version_ext_crcs={crcs}",
            "--dump-section",
            f"__version_ext_names={names}",
            module,
            work / "rust-section-copy.ko",
        ],
        check=True,
    )
    expected = {
        columns[1]: int(columns[0], 16)
        for line in (tree / "metadata/Module.symvers").read_text().splitlines()
        if (columns := line.split())
    }
    selected = names.read_bytes().rstrip(b"\x00").split(b"\x00")
    for name, (crc,) in zip(
        selected, iter_unpack("<I", crcs.read_bytes()), strict=True
    ):
        symbol = name.decode("ascii")
        assert expected.get(symbol) == crc, symbol
    assert selected
    print(f"Rust Binder extended symbol versions verified: {len(selected)}", flush=True)


def guest_busybox(work: Path, lock: Lock) -> Path:
    override = os.environ.get("GUEST_BUSYBOX")
    if not override and lock["target"] == "arm64":
        spec = lock["arm64_busybox"]
        archive = CACHE / Path(spec["url"]).name
        fetch_verified(archive, spec["url"], spec["sha256"])
        package = work / "busybox"
        subprocess.run(["dpkg-deb", "--extract", archive, package], check=True)
        return package / "usr/bin/busybox"
    busybox = which(override or "busybox")
    if busybox is None:
        raise ValueError("Install busybox-static for the guest boot check")
    return Path(busybox)


def initramfs(board: Path, work: Path, lock: Lock) -> Path:
    fixture = work / "root"
    for directory in ("bin", "early-modules", "binderfs", "dev", "proc", "sys"):
        (fixture / directory).mkdir(parents=True)
    copyfile(guest_busybox(work, lock), fixture / "bin/busybox").chmod(0o755)
    copyfile(ROOT / "tests/init", fixture / "init").chmod(0o755)
    copyfile(board / "gki_modules/rust_binder.ko", fixture / "rust_binder.ko")
    for name in DEVICE_MODULES:
        copyfile(board / "goldfish_modules" / name, fixture / name)
    early_modules: tuple[str, ...] = EARLY_MODULES
    if lock["target"] == "arm64":
        early_modules += ("virtio_mmio.ko",)
    (fixture / "early-modules/load-order").write_text(
        "".join(name + "\n" for name in early_modules)
    )
    modules = {path.name: path for path in board.glob("*/*.ko")}
    for name in early_modules:
        copyfile(modules[name], fixture / "early-modules" / name)
    archive = work / "initramfs.cpio.gz"
    members = sorted(
        path.relative_to(fixture).as_posix() for path in fixture.rglob("*")
    )
    with GzipFile(archive, "wb", mtime=0) as stream:
        result = subprocess.run(
            ["cpio", "--quiet", "--null", "-o", "--format=newc", "--owner=0:0"],
            cwd=fixture,
            input=b"".join(os.fsencode(name) + b"\x00" for name in members),
            check=True,
            stdout=subprocess.PIPE,
        )
        stream.write(result.stdout)
    return archive


def boot(board: Path, work: Path, release: str, lock: Lock) -> None:
    image = board / kernel_filename(lock)
    ramdisk = initramfs(board, work, lock)
    disk = work / "virtio.raw"
    with disk.open("wb") as stream:
        stream.write(b"AOSSTUDIO_DEVICE_PROBE")
        stream.truncate(1024 * 1024)
    arm64 = lock["target"] == "arm64"
    host = "aarch64" if arm64 else "x86_64"
    kvm = platform.machine() == host and os.access("/dev/kvm", os.R_OK | os.W_OK)
    acceleration = "kvm" if kvm else "tcg"
    console = (
        "console=ttyAMA0 earlycon=pl011,0x09000000"
        if arm64
        else "8250.nr_uarts=1 console=ttyS0,115200n8"
    )
    command = [
        os.environ.get("GUEST_QEMU", f"qemu-system-{host}"),
        "-machine",
        "virt" if arm64 else "q35",
        "-accel",
        acceleration,
        "-cpu",
        "host" if acceleration == "kvm" else "max",
        "-m",
        "1024",
        "-smp",
        "2",
        "-display",
        "none",
        "-serial",
        "stdio",
        "-monitor",
        "none",
        "-nic",
        "none",
        "-no-reboot",
        "-kernel",
        str(image),
        "-initrd",
        str(ramdisk),
        "-append",
        f"{console} loglevel=6 rdinit=/init panic=1 binder.impl=rust",
        "-drive",
        f"file={disk},format=raw,if=none,id=fixture,readonly=on",
        "-device",
        "virtio-blk-pci,drive=fixture",
    ]
    log = OUT / f"boot-{lock['target']}.log"
    with log.open("wb") as stream:
        subprocess.run(
            command, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=120
        )
    console = log.read_text(errors="replace")
    for marker in (
        f"BINDERFS_OK {release}",
        "RUST_BINDER_ACTIVE_OK",
        "VIRTIO_BOOT_MODULES_OK",
        "VIRTIO_MEDIA_MODULE_OK",
        "VKMS_DRM_DEVICE_OK",
        "GOLDFISH_DRIVER_REGISTRATION_OK",
        "V4L2_LOOPBACK_DEVICE_OK",
    ):
        if marker not in console:
            raise ValueError(f"Missing boot result {marker}. See {log}")
    print(f"Guest boot and module loading verified with {acceleration}. See {log}")


def main() -> None:
    lock = read_lock()
    with TemporaryDirectory(prefix="verify.", dir=OUT) as temporary:
        work = Path(temporary)
        tree = work / "extract"
        tree.mkdir()
        with tarfile.open(OUT / "dist" / package_name(lock)) as archive:
            archive.extractall(tree, filter="data")
        manifest = json.loads((tree / "manifest.json").read_bytes())
        actual = {
            file.relative_to(tree).as_posix(): sha256_file(file)
            for file in tree.rglob("*")
            if file.is_file() and file != tree / "manifest.json"
        }
        if actual != manifest["files"]:
            raise ValueError("Package files do not match the manifest")
        board = tree / "prebuilts/qemu-kernel" / lock["target"] / lock["board_version"]
        release = manifest["kernel_release"]
        verify_modules(tree, board, lock, release)
        verify_rust_versions(tree, board / "gki_modules/rust_binder.ko", work, lock)
        boot(board, work, release, lock)


if __name__ == "__main__":
    main()
