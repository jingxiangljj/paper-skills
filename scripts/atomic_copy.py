#!/usr/bin/env python3
"""Verified same-filesystem atomic copy."""

import argparse
import hashlib
import os
import tempfile
from pathlib import Path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_copy(src: Path, dst: Path) -> None:
    if "<" in str(dst) or ">" in str(dst):
        raise ValueError(f"refused to write file with placeholder name: {dst}")

    data = src.read_bytes()
    src_hash = sha256_bytes(data)

    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{dst.name}.",
        suffix=".tmp",
        dir=str(dst.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        try:
            f = os.fdopen(fd, "wb")
        except Exception:
            os.close(fd)
            raise
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

        tmp_hash = hashlib.sha256(tmp_path.read_bytes()).hexdigest()
        if tmp_hash != src_hash:
            raise RuntimeError(
                f"hash mismatch while copying {src} to {dst}: {src_hash} != {tmp_hash}"
            )

        os.replace(tmp_path, dst)
    except Exception:
        try:
            tmp_path.unlink()
        except (FileNotFoundError, PermissionError):
            pass
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy a file with verified atomic replace.")
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--dst", required=True, type=Path)
    args = parser.parse_args()

    atomic_copy(args.src, args.dst)


if __name__ == "__main__":
    main()
