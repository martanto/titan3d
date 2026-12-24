"""Download the Colima example: terrain, material map and scenario."""

import tempfile
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from titan3d.api.workers.titan2d_setup import download
from titan3d.api.workers.native_titan2d import file_sha256


DEM = "colima-dem.tif"
MATERIAL = "colima-material.tif"
SCENARIO = "colima.yaml"
RELEASE = "colima-example-r1"
PACKAGE = f"titan3d-{RELEASE}.zip"
PACKAGE_URL = (
    f"https://github.com/martanto/titan3d/releases/download/{RELEASE}/{PACKAGE}"
)
PACKAGE_SHA256 = "d8e01980b2adb3c5e73f08a07ccabdea67c2072ff031df556e86e6742c7ece76"


def fetch_colima(folder: Path, archive: Path | None = None) -> None:
    """Put the example's files in ``folder``, which must be empty or not exist yet.

    Args:
        folder: Destination.
        archive: Package that is already on this computer, instead of downloading it.

    Raises:
        ValueError: The folder is in use, or the package is unavailable or damaged.
    """
    if folder.exists():
        if not folder.is_dir() or any(folder.iterdir()):
            raise ValueError(f"{folder} already exists and is not an empty folder")
        folder.rmdir()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".partial-", dir=folder.parent) as work:
        package = archive or Path(work) / PACKAGE
        if archive is None:
            download(PACKAGE_URL, package)
        if file_sha256(package) != PACKAGE_SHA256:
            raise ValueError(
                f"{archive or PACKAGE_URL} does not match the expected SHA-256"
            )
        files = Path(work) / "files"
        try:
            with ZipFile(package) as zipped:
                zipped.extractall(files)
            files.rename(folder)
        except (OSError, BadZipFile) as exc:
            raise ValueError(f"Could not extract the example: {exc}") from exc
