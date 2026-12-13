"""wall add: write an [[image]] entry to sources.toml from an inbox entry."""

import json
import os
import re
import tomllib
from datetime import date
from pathlib import Path

from . import store, stores
from .errors import NotFoundError, UsageError

GENRES = (
    "minimal",
    "abstract",
    "gradient",
    "landscape",
    "night",
    "space",
    "synthwave",
    "scifi",
    "atmosphere",
    "anime-characters",
    "anime-scenery",
    "architecture",
    "autumn",
    "cyberpunk",
    "dark-moody",
    "digital-painting",
    "fantasy",
    "geometric-3d",
    "lofi",
    "macro",
    "night-city",
    "ocean",
    "rain-fog",
    "sunset-sky",
    "winter",
)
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


def build_entry(entry, genre, licence, author, permission_date, base, image_id, title, source_url, owner_exception=None):
    lines = ["[[image]]", f"id = {toml_string(image_id)}", f"genre = {toml_string(genre)}"]
    lines.append(f"title = {toml_string(title)}")
    lines.append(f"licence = {toml_string(licence)}")
    lines.append(f"author = {toml_string(author)}")
    lines.append(f"source = {toml_string(source_url)}")
    if permission_date:
        lines.append(f"permission_date = {toml_string(permission_date)}")
    if owner_exception:
        lines += ['exception = "owner"', f"exception_date = {toml_string(owner_exception)}"]
    if base:
        lines.append("base = true")
    lines.append(f"sha256 = {toml_string(entry['sha256'])}")
    lines.append(f"width = {int(entry['width'])}")
    lines.append(f"height = {int(entry['height'])}")
    return "\n".join(lines) + "\n"


def check_date(value, option):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise UsageError(f"{option} must look like YYYY-MM-DD")
    date.fromisoformat(value)


def add(root, name, genre, licence=None, permission_date=None, author=None, base=False, image_id=None, title=None, store_config=None, owner_exception=None):
    """Write one entry to the store's sources file. A store with licences = "any" takes unknown licences, any genre slug and any size."""
    store_config = store_config or stores.BUILT_IN
    open_policy = store_config.open_policy
    entry = store.find_entry(root, name)
    if not entry:
        raise NotFoundError(f"no inbox entry named {name} (see `wall list`)")
    if open_policy and genre not in GENRES:
        raise UsageError(f"unknown genre {genre}; one of: {', '.join(GENRES)}")
    if not open_policy and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", genre):
        raise UsageError(f"genre {genre}: lowercase letters, digits and - only")
    if licence and permission_date:
        raise UsageError("give --licence or --permission-date, not both")
    if permission_date:
        check_date(permission_date, "--permission-date")
    if owner_exception:
        check_date(owner_exception, "--owner-exception")
        if permission_date or (licence and licence.lower() != "unknown"):
            raise UsageError("--owner-exception is for an unknown licence only")
        licence = "unknown"
    if not licence and not permission_date:
        licence = LICENCE_ALIASES.get(entry.get("licence", "unknown").lower(), entry.get("licence", "unknown"))
    licence = LICENCE_ALIASES.get((licence or "").lower(), licence)
    if permission_date:
        licence = "permission"
    elif not licence or licence.lower() == "unknown":
        licence = "unknown"
        if open_policy and not owner_exception:
            raise NotFoundError(PERMISSION_HELP)
    author = author or entry.get("author")
    if not author:
        raise UsageError("the author is unknown; pass --author")
    if not store.entry_files(root, entry)["original"].is_file():
        raise NotFoundError("the original is missing from local/objects; fetch it again")
    if open_policy and (entry["width"] < MIN_SIZE[0] or entry["height"] < MIN_SIZE[1]):
        raise UsageError(f"{entry['width']}x{entry['height']} is below the minimum {MIN_SIZE[0]}x{MIN_SIZE[1]}")
    sources_path = store.sources_path(root, store_config.sources)
    sources_path.parent.mkdir(parents=True, exist_ok=True)
    text = sources_path.read_text(encoding="utf-8") if sources_path.is_file() else f"# Private list of the {store_config.name} store; written by `wall add`.\n"
    existing = tomllib.loads(text).get("image", [])
    if any(item.get("sha256") == entry["sha256"] for item in existing):
        raise UsageError(f"this image (same sha256) is already in {store_config.sources}")
    if image_id and any(item.get("id") == image_id for item in existing):
        raise UsageError(f"id {image_id} is already used; replacing an image is not supported in v0.1")
    image_id = image_id or next_id(genre, [item.get("id", "") for item in existing])
    block = build_entry(
        entry, genre, licence, author, permission_date, base, image_id,
        title or entry.get("title") or entry["name"], entry.get("outbound_link") or entry.get("page_url", ""), owner_exception,
    )
    new_text = text.rstrip("\n") + "\n\n" + block
    tomllib.loads(new_text)
    part = sources_path.with_name(sources_path.name + ".part")
    part.write_text(new_text, encoding="utf-8")
    os.replace(part, sources_path)
    return {"id": image_id, "licence": licence, "author": author, "sha256": entry["sha256"], "entry": block, "store": store_config.name}
