from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path, PurePosixPath


def create_portable_zip(source: Path, output: Path) -> list[str]:
    source = source.resolve(strict=True)
    output = output.resolve()
    if not source.is_dir():
        raise ValueError("source must be a directory")
    if output == source or source in output.parents:
        raise ValueError("output ZIP must be outside the source directory")

    files = sorted(
        (path for path in source.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(source).as_posix(),
    )
    if not files:
        raise ValueError("source directory contains no files")

    names: list[str] = []
    seen: set[str] = set()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        output,
        mode="x",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for path in files:
            relative = PurePosixPath(path.relative_to(source).as_posix())
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"unsafe source path: {relative}")
            member = (PurePosixPath(source.name) / relative).as_posix()
            if "\\" in member or member in seen:
                raise ValueError(f"invalid or duplicate ZIP member: {member}")
            seen.add(member)
            names.append(member)
            with path.open("rb") as source_file, archive.open(member, "w") as target:
                shutil.copyfileobj(source_file, target)

    with zipfile.ZipFile(output, mode="r") as archive:
        written = archive.namelist()
        if written != names:
            raise RuntimeError("ZIP member order or names changed during creation")
        if len(written) != len(set(written)):
            raise RuntimeError("ZIP contains duplicate members")
        for member in written:
            path = PurePosixPath(member)
            if "\\" in member or path.is_absolute() or ".." in path.parts:
                raise RuntimeError(f"unsafe ZIP member: {member}")

    return names


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    names = create_portable_zip(args.source, args.output)
    print(f"ZIP_ENTRY_COUNT={len(names)}")
    print("ZIP_SPEC_GATE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
