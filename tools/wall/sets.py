"""wall set build / wall gc / wall migrate-store."""

import hashlib
import os
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import library, names, store
from .errors import NotFoundError, UsageError


def build_set(root, name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
        raise UsageError("set name: lowercase letters, digits, . _ -")
    sources = Path(root) / "sources.toml"
    images = tomllib.loads(sources.read_text(encoding="utf-8")).get("image", []) if sources.is_file() else []
    listed = [
        {"id": item["id"], "sha256": item["sha256"], "present": store.has_object(root, item["sha256"])}
        for item in images
        if item.get("sha256") and not item.get("withdrawn")
    ]
    data = {"name": name, "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "images": listed}
    path = store.sets_dir(root) / f"{name}.json"
    store.write_json_atomic(path, data)
    return {"path": str(path), "images": len(listed), "present": sum(1 for item in listed if item["present"])}


def gc(root, dry_run):
    if not dry_run:
        library.rebuild(root)
    doomed = store.unreferenced_objects(root)
    size = sum(path.stat().st_size for paths in doomed.values() for path in paths)
    if not dry_run:
        for paths in doomed.values():
            for path in paths:
                path.unlink(missing_ok=True)
        index = store.Index(root)
        index.forget_hashes(set(doomed))
        for folder in store.objects_dir(root).glob("*"):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        library.rebuild(root)
    return {"objects": sorted(doomed), "bytes": size, "deleted": not dry_run}


def migrate_store(root):
    """Move image files of old-style inbox folders into the object store and drop them from the folder."""
    moved = 0
    index = store.Index(root)
    for entry in store.list_entries(root):
        folder = Path(entry["dir"])
        originals = [path for path in folder.glob("original.*") if path.suffix != ".part"]
        if not originals:
            continue
        original = originals[0]
        sha = entry.get("sha256") or hashlib.sha256(original.read_bytes()).hexdigest()
        ext = original.suffix.lstrip(".")
        paths = store.object_paths(root, sha, ext)
        paths["original"].parent.mkdir(parents=True, exist_ok=True)
        for source, target in ((original, paths["original"]), (folder / "thumb.webp", paths["thumb"]), (folder / "screen.webp", paths["screen"])):
            if source.exists():
                if target.exists():
                    source.unlink()
                else:
                    os.replace(source, target)
        info = {key: entry.get(key) for key in ("width", "height", "bytes", "ahash")}
        info["ext"] = ext
        if not paths["info"].exists():
            store.write_json_atomic(paths["info"], info)
        entry.update({"sha256": sha, "ext": ext})
        store.write_entry(root, entry)
        index.set(f"{entry['source']}:{entry['slug']}", {"sha256": sha, "entry": f"{entry['source']}/{entry['slug']}"})
        moved += 1
    return {"migrated": moved, "named": ensure_names(root)}


def _move_entry(root, entry, new_name, index):
    """Write the entry under a new name, remove the old folder, and repoint the index."""
    old_name = entry["name"]
    old_folder = Path(entry["dir"])
    entry["name"] = new_name
    store.write_entry(root, entry)
    old_folder.joinpath("meta.json").unlink(missing_ok=True)
    try:
        old_folder.rmdir()
    except OSError:
        pass
    for key, value in list(index.ids.items()):
        if value.get("entry") == f"{entry['source']}/{old_name}":
            index.ids[key] = {**value, "entry": f"{entry['source']}/{new_name}"}
    index.save()
    for other in store.list_entries(root):
        if f"{entry['source']}/{old_name}" in other.get("also_from", []):
            other["also_from"] = sorted(
                f"{entry['source']}/{new_name}" if item == f"{entry['source']}/{old_name}" else item for item in other["also_from"]
            )
            store.write_entry(root, other)


def ensure_names(root):
    """Give every entry without a readable `name` one, and move its folder to match."""
    index = store.Index(root)
    named = 0
    for entry in store.list_entries(root):
        if not entry.pop("_unnamed", False):
            continue
        taken = [other["name"] for other in store.list_entries(root) if not other.get("_unnamed")]
        prefix = "anime" if entry.get("category") == "anime" else (entry.get("genre") or entry["source"])
        name = names.build_name(prefix, names.subject_words(entry.get("title"), entry.get("tags")), taken)
        entry.setdefault("slug", entry["name"])
        _move_entry(root, entry, name, index)
        named += 1
    return named


def rename(root, name, new_name):
    names.validate_name(new_name)
    entry = store.find_entry(root, name)
    if not entry:
        raise NotFoundError(f"no inbox entry named {name} (see `wall list`)")
    if any(other["name"] == new_name and other["source"] == entry["source"] for other in store.list_entries(root)):
        raise UsageError(f"the name {new_name} is already used")
    old = entry["name"]
    entry.pop("_unnamed", None)
    entry["renamed"] = True
    _move_entry(root, entry, new_name, store.Index(root))
    library.rebuild(root)
    return {"old": f"{entry['source']}/{old}", "new": f"{entry['source']}/{new_name}"}
