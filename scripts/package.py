"""Package the built kernel and the board's selected module inventory."""

import argparse
from gzip import GzipFile
import json
from pathlib import Path
from shutil import copyfile, copytree, ignore_patterns
import tarfile
from tempfile import TemporaryDirectory

from build_common.fetch import sha256_file

from inputs import ROOT, Lock, package_name, read_lock

OUT = ROOT / "out"


def kernel_filename(lock: Lock) -> str:
    suffix = "-gz" if lock["target"] == "arm64" else ""
    return f"kernel-{lock['board_version']}{suffix}"


def tar_metadata(item: tarfile.TarInfo) -> tarfile.TarInfo:
    item.uid = item.gid = 0
    item.uname = item.gname = "root"
    item.mtime = 0
    item.mode = 0o755 if item.isdir() else 0o644
    return item


def package(build: Path, lock: Lock) -> Path:
    kernel = build / "kernel"
    release = (kernel / "include/config/kernel.release").read_text().strip()
    if not release.startswith(lock["version"] + "-"):
        raise ValueError(f"Unexpected kernel release: {release}")
    module_files: dict[str, Path] = {}
    for root in (kernel, build / "extensions"):
        for module in root.rglob("*.ko"):
            if module.name in module_files:
                raise ValueError(f"Ambiguous module name: {module.name}")
            module_files[module.name] = module

    dist = OUT / "dist"
    dist.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="package.", dir=OUT) as temporary:
        work = Path(temporary)
        tree = work / "tree"
        board = tree / "prebuilts/qemu-kernel" / lock["target"] / lock["board_version"]
        board.mkdir(parents=True)
        image = {
            "x86_64": "arch/x86/boot/bzImage",
            "arm64": "arch/arm64/boot/Image.gz",
        }[lock["target"]]
        copyfile(kernel / image, board / kernel_filename(lock))
        for category, modules in lock["modules"].items():
            stage = board / category
            stage.mkdir()
            for name in modules:
                if name not in module_files:
                    raise ValueError(f"Missing board module: {name}")
                copyfile(module_files[name], stage / name)

        metadata = tree / "metadata"
        metadata.mkdir()
        for name in (".config", "Module.symvers", "modules.builtin"):
            copyfile(kernel / name, metadata / name)
        copytree(
            ROOT / "patches",
            metadata / "patches",
            ignore=ignore_patterns("arm64") if lock["target"] == "x86_64" else None,
        )
        copytree(ROOT / "builders", metadata / "builders")

        licenses = tree / "licenses"
        licenses.mkdir()
        source = build / "source/common"
        for name in (
            "COPYING",
            "LICENSES/preferred/GPL-2.0",
            "LICENSES/exceptions/Linux-syscall-note",
        ):
            copyfile(source / name, licenses / Path(name).name)
        copyfile(
            build / "source/virtio-media/LICENSE", licenses / "virtio-media-LICENSE"
        )
        for name in ("COPYRIGHT", "LICENSE-APACHE", "LICENSE-MIT"):
            copyfile(
                build / f"rust-src-{lock['rust_version']}" / name,
                licenses / f"Rust-{name}",
            )
        copyfile(ROOT / "LICENSE", licenses / "AOSStudio-LICENSE")
        record = {
            "kernel_release": release,
            "files": {
                path.relative_to(tree).as_posix(): sha256_file(path)
                for path in sorted(tree.rglob("*"))
                if path.is_file()
            },
        }
        (tree / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")

        output = dist / package_name(lock)
        pending = work / output.name
        with (
            pending.open("wb") as stream,
            GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as compressed,
            tarfile.open(fileobj=compressed, mode="w|") as archive,
        ):
            for path in sorted(tree.iterdir()):
                archive.add(path, arcname=path.name, filter=tar_metadata)
        pending.replace(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    print(package(parser.parse_args().build, read_lock()))
