"""Fetch the pinned kernel source trees and materialize a clean build input."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
from typing import NotRequired, TypedDict, cast

from build_common.fetch import fetch_verified

ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = ROOT / "locks/inputs.json"
CACHE = ROOT / "out/inputs"
OBJECT_ID = re.compile(r"[a-f0-9]{40}")
GIT_ENV = os.environ | {
    "GIT_CONFIG_COUNT": "0",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_NO_REPLACE_OBJECTS": "1",
}


class Source(TypedDict):
    url: str
    commit: str
    tree: str
    license: str


class Tool(TypedDict):
    url: str
    sha256: str
    license: str


class ModuleDelta(TypedDict):
    add: list[str]
    remove: NotRequired[list[str]]


class Lock(TypedDict):
    version: str
    source_epoch: int
    target: str
    board_version: str
    rust_version: str
    sources: dict[str, Source]
    tools: dict[str, Tool]
    modules: dict[str, list[str]]
    arm64_modules: dict[str, ModuleDelta]
    arm64_busybox: Tool


def read_lock() -> Lock:
    lock = cast(Lock, json.loads(LOCK_FILE.read_bytes()))
    target = os.environ.get("GUEST_ARCH", lock["target"])
    if target not in ("x86_64", "arm64"):
        raise ValueError(f"Unsupported guest architecture: {target}")
    lock["target"] = target
    if target == "arm64":
        for category, delta in lock["arm64_modules"].items():
            lock["modules"][category] = sorted(
                (set(lock["modules"][category]) - set(delta.get("remove", [])))
                | set(delta["add"])
            )
    return lock


def package_name(lock: Lock) -> str:
    return f"aosstudio-guest-kernel-{lock['version']}-{lock['target']}.tar.gz"


def git(path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-C",
            path,
            "-c",
            "protocol.allow=never",
            "-c",
            "protocol.https.allow=always",
            "-c",
            "http.followRedirects=false",
            *args,
        ],
        env=GIT_ENV,
        text=True,
        stdout=subprocess.PIPE,
        check=check,
    )


def fetch_source(name: str, source: Source) -> None:
    if Path(name).name != name or name in (".", ".."):
        raise ValueError(f"Invalid source name: {name}")
    commit, tree, url = source["commit"], source["tree"], source["url"]
    if not url.startswith("https://") or not all(
        OBJECT_ID.fullmatch(value) for value in (commit, tree)
    ):
        raise ValueError(f"Expected HTTPS and full Git object IDs for {name}")
    cached = CACHE / name
    if not cached.is_dir():
        cached.mkdir(parents=True)
        git(cached, "init", "--bare", "--quiet")
    rewrite = git(
        cached,
        "config",
        "--get-regexp",
        r"^url\..*\.(insteadof|pushinsteadof)$",
        check=False,
    )
    if rewrite.returncode != 1:
        raise ValueError(f"Unexpected Git URL rewrite settings in {cached}")
    probe = git(
        cached, "rev-parse", "--verify", "--quiet", f"{commit}^{{tree}}", check=False
    )
    if probe.returncode:
        print(f"Fetching {name} at {commit}", flush=True)
        git(
            cached,
            "-c",
            "fetch.fsckObjects=true",
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            "--depth=1",
            url,
            commit,
        )
        probe = git(cached, "rev-parse", "--verify", f"{commit}^{{tree}}")
    if probe.stdout.strip() != tree:
        raise ValueError(f"Git tree mismatch for {name} at {commit}")


def materialize(source_dir: Path, name: str, source: Source) -> None:
    target = source_dir / name
    target.mkdir()
    with subprocess.Popen(
        ["git", "-C", CACHE / name, "archive", "--format=tar", source["commit"]],
        env=GIT_ENV,
        stdout=subprocess.PIPE,
    ) as archive:
        assert archive.stdout is not None
        subprocess.run(
            ["tar", "--extract", "--directory", target, "--no-same-owner"],
            stdin=archive.stdout,
            check=True,
        )
        if archive.wait():
            raise ValueError(f"Could not unpack {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--package-name", action="store_true")
    parser.add_argument("--source-epoch", action="store_true")
    parser.add_argument("--rust-version", action="store_true")
    parser.add_argument("--target", action="store_true")
    args = parser.parse_args()
    lock = read_lock()
    if args.package_name:
        print(package_name(lock))
        return
    if args.source_epoch:
        print(lock["source_epoch"])
        return
    if args.rust_version:
        print(lock["rust_version"])
        return
    if args.target:
        print(lock["target"])
        return
    sources = lock["sources"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(fetch_source, name, spec) for name, spec in sources.items()]
        jobs.extend(
            pool.submit(fetch_verified, CACHE / name, spec["url"], spec["sha256"])
            for name, spec in lock["tools"].items()
        )
        for job in jobs:
            job.result()
    if args.stage:
        args.stage.mkdir(parents=True)
        for name, spec in sources.items():
            materialize(args.stage, name, spec)


if __name__ == "__main__":
    main()
