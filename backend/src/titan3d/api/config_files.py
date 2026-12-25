"""YAML configurations that a client uploads or downloads."""

import re

from fastapi import UploadFile
from fastapi.responses import PlainTextResponse

from titan3d.api.errors import BadRequest


MAX_YAML_BYTES = 256 * 1024


async def read_config(file: UploadFile) -> str:
    """Text of an uploaded configuration."""
    raw = await file.read(MAX_YAML_BYTES + 1)
    if len(raw) > MAX_YAML_BYTES:
        raise BadRequest("Config files are limited to 256 KB.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BadRequest("Config must be UTF-8 text.") from exc


def yaml_download(text: str, name: str) -> PlainTextResponse:
    """A configuration as a file named after its title."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:60]
    return PlainTextResponse(
        text,
        media_type="application/x-yaml",
        headers={"Content-Disposition": f'attachment; filename="{safe}.yaml"'},
    )
