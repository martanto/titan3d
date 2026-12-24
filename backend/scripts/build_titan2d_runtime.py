"""Build the small Titan2D 4.2.0 runtime package that ``titan3d titan2d setup`` downloads.

Maintainer script; users never run it. From ``backend/``, with Docker running:

    uv run python scripts/build_titan2d_runtime.py OFFICIAL_ARCHIVE -o OUTPUT_DIR

The ``titan`` binary and its libraries are copied unchanged from the official
archive. Only files the solver never loads are left out. Symlinks become regular
files, so the package can be extracted on any operating system. The build is
reproducible: the same inputs give the same SHA-256.
"""

import io
import gzip
import tarfile
import argparse
import posixpath
import subprocess
import urllib.request
from hashlib import sha256
from pathlib import Path

from titan3d.config import Settings
from titan3d.api.workers.native_titan2d import (
    ROOT,
    BINARY,
    PACKAGE,
    PLATFORM,
    ARCHIVE_URL,
    BINARY_SHA256,
    ARCHIVE_SHA256,
)


DEP = f"{ROOT}/lib/titan2d_dep"
PYTHON = f"{DEP}/lib/python2.7/"
# Names the loader asks for (from ldd); other library names are build-time only.
LIBRARIES = {
    f"{DEP}/lib/{name}"
    for name in (
        "libpython2.7.so.1.0",
        "libgdal.so.20",
        "libhdf5_cpp.so.11",
        "libhdf5.so.10",
        "libz.so.1",
    )
}
# Third-party packages, tests and GUI tools. titan.py imports only the standard library.
PYTHON_UNUSED = ("site-packages", "test", "idlelib", "lib-tk", "lib2to3", "ensurepip")
KEEP = (f"{ROOT}/lib/python2.7/site-packages/titan/", f"{DEP}/share/gdal/")
KEEP_FILES = {BINARY, f"{DEP}/include/zlib.h"}  # zlib.h carries the zlib licence

LIBGOMP_IMAGE = Settings.model_fields["native_titan2d_image"].default
LIBGOMP_VERSION = "8.4.0-1ubuntu1~18.04"
LICENCES = {
    "titan2d-COPYING": "https://raw.githubusercontent.com/TITAN2D/titan2d/v4.2.0/COPYING",
    "hdf5-COPYING": "https://raw.githubusercontent.com/HDFGroup/hdf5/hdf5-1_8_16/COPYING",
}


def wanted(name: str) -> bool:
    """Whether the solver needs this archive member."""
    if name in KEEP_FILES or name in LIBRARIES or name.startswith(KEEP):
        return True
    if not name.startswith(PYTHON) or name.endswith((".pyc", ".pyo")):
        return False
    return name.removeprefix(PYTHON).split("/")[0] not in PYTHON_UNUSED


def resolve(archive: tarfile.TarFile, member: tarfile.TarInfo) -> tarfile.TarInfo:
    """Follow symlinks inside the archive to a regular file."""
    while member.issym():
        folder = posixpath.dirname(member.name)
        target = posixpath.normpath(posixpath.join(folder, member.linkname))
        member = archive.getmember(target)
    return member


def libgomp() -> dict[str, bytes]:
    """OpenMP runtime and its licence from the pinned Ubuntu package."""
    script = (
        "set -e; cd /tmp; apt-get update -qq >&2; "
        f"apt-get download -qq libgomp1={LIBGOMP_VERSION} gcc-8-base={LIBGOMP_VERSION} >&2; "
        "for p in *.deb; do dpkg -x $p x; done; cd x; "
        "cp usr/lib/x86_64-linux-gnu/libgomp.so.1.0.0 libgomp.so.1; "
        "cp usr/share/doc/gcc-8-base/copyright libgomp-copyright; "
        "tar -c libgomp.so.1 libgomp-copyright"
    )
    command = ["docker", "run", "--rm", "--platform", PLATFORM, LIBGOMP_IMAGE]
    data = subprocess.run(
        [*command, "bash", "-c", script], stdout=subprocess.PIPE, check=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {m.name: _read(tar, m) for m in tar.getmembers()}


def _read(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    handle = archive.extractfile(member)
    if handle is None:
        raise ValueError(f"{member.name} is not a regular file")
    return handle.read()


def build(source: Path, out_dir: Path) -> Path:
    """Write the package and return its path."""
    raw = source.read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise SystemExit(f"{source} is not the official Titan2D 4.2.0 archive")
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for member in archive.getmembers():
            if not member.isdir() and wanted(member.name):
                files[member.name] = _read(archive, resolve(archive, member))
    missing = (LIBRARIES | KEEP_FILES) - files.keys()
    if missing:
        raise SystemExit(f"Missing from the archive: {sorted(missing)}")
    if sha256(files[BINARY]).hexdigest() != BINARY_SHA256:
        raise SystemExit("The titan binary has an unexpected SHA-256")

    gomp = libgomp()
    files[f"{DEP}/lib/libgomp.so.1"] = gomp["libgomp.so.1"]
    files[f"{ROOT}/licences/libgomp-copyright"] = gomp["libgomp-copyright"]
    for name, url in LICENCES.items():
        with urllib.request.urlopen(url, timeout=60) as response:
            files[f"{ROOT}/licences/{name}"] = response.read()
    files[f"{ROOT}/SOURCE.txt"] = f"""\
Titan2D 4.2.0 runtime for titan3d, revision {PACKAGE.rsplit("-", 1)[1]}

Unmodified files selected from the official Titan2D portable release:
  {ARCHIVE_URL}
  SHA-256 {ARCHIVE_SHA256}

Left out: Java runtime and GUI, examples, documentation, headers, and Python
packages and tests that the solver does not load. Symlinks are stored as files.

Added: libgomp.so.1 from the Ubuntu 18.04 package libgomp1 {LIBGOMP_VERSION}.
Source code: https://launchpad.net/ubuntu/+source/gcc-8/{LIBGOMP_VERSION}

Licences: licences/ (Titan2D, HDF5, libgomp), lib/titan2d_dep/share/gdal/LICENSE.TXT
(GDAL), lib/titan2d_dep/lib/python2.7/LICENSE.txt (Python) and
lib/titan2d_dep/include/zlib.h (zlib).
Titan2D source code: https://github.com/TITAN2D/titan2d/tree/v4.2.0
""".encode()

    if len({name.lower() for name in files}) != len(files):
        raise SystemExit("File names clash on case-insensitive file systems")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{PACKAGE}.tar.gz"
    with (
        target.open("wb") as handle,
        gzip.GzipFile("", "wb", 9, handle, mtime=0) as zipped,
        tarfile.open(fileobj=zipped, mode="w", format=tarfile.GNU_FORMAT) as tar,
    ):
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name == BINARY or ".so" in name else 0o644
            tar.addfile(info, io.BytesIO(data))
    size = sum(map(len, files.values())) / 1e6
    print(f"{len(files)} files, {size:.0f} MB unpacked")
    return target


def main() -> None:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="official Titan2D 4.2.0 archive")
    parser.add_argument("-o", "--out", type=Path, required=True)
    args = parser.parse_args()
    target = build(args.source, args.out)
    data = target.read_bytes()
    print(f"{target}\n{len(data) / 1e6:.1f} MB\nSHA-256 {sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
