"""wall add: write an [[image]] entry to sources.toml from an inbox entry."""

import json
import os
import re
import tomllib
from datetime import date
from pathlib import Path

from . import store
from .errors import NotFoundError, UsageError

GENRES = ("minimal", "abstract", "gradient", "landscape", "night", "space", "synthwave", "scifi", "atmosphere")
MIN_SIZE = (3840, 2160)
LICENCE_ALIASES = {"pexels license": "Pexels-License", "pexels-license": "Pexels-License"}
PERMISSION_HELP = (
    "This image has no known licence. A link from a wallpaper site or Pinterest is not a right to the image. "
    "Find the author's page; if it gives an open licence, pass --licence <SPDX id> (for example CC0-1.0, CC-BY-4.0). "
    "Otherwise ask the author to allow the work in the RachiOS wallpaper sets, then pass --permission-date YYYY-MM-DD "
    "(the answer itself is kept privately, outside this repository). See 'Adding a work by someone else' in CONTRIBUTING.md."
)


def toml_string(value):
    return json.dumps(str(value), ensure_ascii=False)


def next_id(genre, existing_ids):
    numbers = [int(match.group(1)) for item in existing_ids if (match := re.fullmatch(rf"{re.escape(genre)}-(\d+)", item))]
    return f"{genre}-{max(numbers, default=0) + 1:03d}"


def build_entry(entry, genre, licence, author, permission_date, base, image_id, title, source_url):
    lines = ["[[image]]", f"id = {toml_string(image_id)}", f"genre = {toml_string(genre)}"]
    lines.append(f"title = {toml_string(title)}")
    lines.append(f"licence = {toml_string(licence)}")
    lines.append(f"author = {toml_string(author)}")
    lines.append(f"source = {toml_string(source_url)}")
    if permission_date:
        lines.append(f"permission_date = {toml_string(permission_date)}")
    if base:
        lines.append("base = true")
    lines.append(f"sha256 = {toml_string(entry['sha256'])}")
    lines.append(f"width = {int(entry['width'])}")
    lines.append(f"height = {int(entry['height'])}")
    return "\n".join(lines) + "\n"


def add(root, name, genre, licence=None, permission_date=None, author=None, base=False, image_id=None, title=None):
    entry = store.find_entry(root, name)
    if not entry:
        raise NotFoundError(f"no inbox entry named {name} (see `wall list`)")
    if genre not in GENRES:
        raise UsageError(f"unknown genre {genre}; one of: {', '.join(GENRES)}")
    if licence and permission_date:
        raise UsageError("give --licence or --permission-date, not both")
    if permission_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", permission_date):
        raise UsageError("--permission-date must look like YYYY-MM-DD")
    if permission_date:
        date.fromisoformat(permission_date)
    if not licence and not permission_date:
        licence = LICENCE_ALIASES.get(entry.get("licence", "unknown").lower(), entry.get("licence", "unknown"))
    licence = LICENCE_ALIASES.get((licence or "").lower(), licence)
    if permission_date:
        licence = "permission"
    elif not licence or licence.lower() == "unknown":
        raise NotFoundError(PERMISSION_HELP)
    author = author or entry.get("author")
    if not author:
        raise UsageError("the author is unknown; pass --author")
    if not store.entry_files(root, entry)["original"].is_file():
        raise NotFoundError("the original is missing from local/objects; fetch it again")
    if entry["width"] < MIN_SIZE[0] or entry["height"] < MIN_SIZE[1]:
        raise UsageError(f"{entry['width']}x{entry['height']} is below the minimum {MIN_SIZE[0]}x{MIN_SIZE[1]}")
    sources_path = Path(root) / "sources.toml"
    text = sources_path.read_text(encoding="utf-8")
    existing = tomllib.loads(text).get("image", [])
    if any(item.get("sha256") == entry["sha256"] for item in existing):
        raise UsageError("this image (same sha256) is already in sources.toml")
    if image_id and any(item.get("id") == image_id for item in existing):
        raise UsageError(f"id {image_id} is already used; replacing an image is not supported in v0.1")
    image_id = image_id or next_id(genre, [item.get("id", "") for item in existing])
    block = build_entry(
        entry, genre, licence, author, permission_date, base, image_id,
        title or entry.get("title") or entry["name"], entry.get("outbound_link") or entry.get("page_url", ""),
    )
    new_text = text.rstrip("\n") + "\n\n" + block
    tomllib.loads(new_text)
    part = sources_path.with_name("sources.toml.part")
    part.write_text(new_text, encoding="utf-8")
    os.replace(part, sources_path)
    return {"id": image_id, "licence": licence, "author": author, "sha256": entry["sha256"], "entry": block}
