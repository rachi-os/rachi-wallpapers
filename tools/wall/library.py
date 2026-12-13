"""local/library/<genre>/<name>.<ext>: hard links to the objects, for browsing in a file manager."""

import os
import shutil
from pathlib import Path

from . import store

LIBRARY = "library"
PLAIN_EXTENSIONS = ("jpg", "png")


def library_dir(root):
    return store.local_dir(root) / LIBRARY


def wanted(root):
    """{library path: object path} for every entry that has its files."""
    result = {}
    for entry in store.list_entries(root):
        if not entry.get("sha256"):
            continue
        files = store.entry_files(root, entry)
        if not files["original"].is_file():
            continue
        folder = library_dir(root) / (entry.get("genre") or "unsorted")
        name = entry["name"]
        result[folder / f"{name}.{files['original'].suffix.lstrip('.')}"] = files["original"]
        if files["original"].suffix.lstrip(".") not in PLAIN_EXTENSIONS and files["screen"].is_file():
            result[folder / f"{name}.screen.webp"] = files["screen"]
    return result


def _link(source, target, warnings):
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
        warning = f"hard link not possible for {target.name}; copied instead (library uses extra space)"
        if warning not in warnings:
            warnings.append(warning)


def rebuild(root):
    """Make the library match the entries: link what is missing, remove what no longer matches."""
    base = library_dir(root)
    wanted_paths = wanted(root)
    warnings, linked, removed = [], 0, 0
    if base.is_dir():
        for path in sorted(base.rglob("*")):
            if path.is_file() and (path not in wanted_paths or not _same(path, wanted_paths[path])):
                path.unlink()
                removed += 1
    for target, source in wanted_paths.items():
        if not target.exists():
            _link(source, target, warnings)
            linked += 1
    if base.is_dir():
        for folder in sorted(base.rglob("*"), reverse=True):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
    return {"path": str(base), "files": len(wanted_paths), "linked": linked, "removed": removed, "warnings": warnings}


def _same(path, source):
    try:
        return os.path.samefile(path, source)
    except OSError:
        return False


def listing(root):
    base = library_dir(root)
    return sorted(str(path.relative_to(base)) for path in base.rglob("*") if path.is_file()) if base.is_dir() else []
