"""titan3d: a Python re-implementation of the Titan2D granular-flow model."""

from importlib.metadata import PackageNotFoundError, version as _version


try:
    __version__ = _version("titan3d")
except PackageNotFoundError:
    # An uninstalled source checkout has no distribution metadata.
    import tomllib
    from pathlib import Path

    __version__ = "0+unknown"
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if pyproject.is_file():
        with pyproject.open("rb") as f:
            project = tomllib.load(f)["project"]
        if project["name"] == "titan3d":
            __version__ = project["version"]
