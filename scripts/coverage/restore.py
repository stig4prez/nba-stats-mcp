"""Verify payloads and restore a research ZIP into an empty destination."""

import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def restore(path, dest, expected):
    if dest.exists():
        raise FileExistsError(dest)
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("archive checksum")
    with ZipFile(path) as src, tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        files = json.loads(src.read("manifest.json"))["sha256"]
        if (
            set(src.namelist()) != set(files) | {"manifest.json"}
            or len(src.namelist()) != len(files) + 1
        ):
            raise ValueError("inventory")
        for name, digest in files.items():
            target = (Path(tmp) / name).resolve()
            if not target.is_relative_to(Path(tmp).resolve()):
                raise ValueError("unsafe path")
            target.parent.mkdir(parents=True, exist_ok=True)
            data = src.read(name)
            if sha256(data).hexdigest() != digest:
                raise ValueError(name)
            target.write_bytes(data)
        (Path(tmp) / "manifest.json").write_bytes(src.read("manifest.json"))
        Path(tmp).rename(dest)
    return len(files)


def pack(target, folders):
    hashes = {}
    with ZipFile(target, "x", ZIP_DEFLATED) as z:
        for name, folder in folders.items():
            for path in sorted(folder.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                key = name + "/" + str(path.relative_to(folder))
                data = path.read_bytes()
                hashes[key] = sha256(data).hexdigest()
                z.writestr(key, data)
        z.writestr(
            "manifest.json",
            json.dumps(
                dict(
                    sha256=hashes,
                    games=sorted(p.stem for p in (folders["cache"] / "derived").glob("*.json")),
                ),
                indent=2,
            ),
        )
    print(sha256(target.read_bytes()).hexdigest(), target.name)


if __name__ == "__main__":
    print(restore(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]))
