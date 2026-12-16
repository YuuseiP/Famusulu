"""Fails when a folder contains build-machine details (user name in a path, computer name, source path).

usage: python check_release.py <folder> <word> [<word> ...]

Looks at raw bytes (UTF-8 and UTF-16) of every file, inside zip files, and inside the compressed Python archive
that PyInstaller puts into the exe. Run it with the interpreter that has PyInstaller."""
import marshal
import re
import sys
import zipfile
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

REPO_LINK = re.compile(rb"github\.com/[\w-]+")  # the account name in a link is public


def blobs(path: Path):
    data = path.read_bytes()
    yield "", data
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                yield n, z.read(n)
    if path.suffix == ".exe":
        try:
            exe = CArchiveReader(str(path))
        except Exception:
            return  # not made by PyInstaller
        for name in exe.toc:
            if name.endswith(".pyz"):
                pyz = exe.open_embedded_archive(name)
                for module in pyz.toc:
                    code = pyz.extract(module)
                    if code is not None:
                        yield f"{name}:{module}", code if isinstance(code, bytes) else marshal.dumps(code)
            else:
                yield name, exe.extract(name)


def main() -> int:
    root, words = Path(sys.argv[1]), sys.argv[2:]
    needles = {w.lower(): [w.lower().encode("utf-8"), w.lower().encode("utf-16-le")] for w in words}
    found = scanned = 0
    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        for inner, data in blobs(f):
            scanned += 1
            low = REPO_LINK.sub(b"", data.lower())
            for word, forms in needles.items():
                if any(n in low for n in forms):
                    found += 1
                    print(f"FOUND {word!r} in {f.relative_to(root)} {inner}")
    print(f"{scanned} files and archive members scanned for {len(words)} words: {found} hits")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
