"""The local layout under local/ (git-ignored).

  objects/<aa>/<sha256>.<ext>          the original, kept once
  objects/<aa>/<sha256>.thumb.webp     480 px preview
  objects/<aa>/<sha256>.screen.webp    1920 px preview
  objects/<aa>/<sha256>.json           what is known of the bytes: size, average hash
  inbox/<source>/<name>/meta.json      one entry per source id, readable name; holds the sha256, no image files
  library/<genre>/<name>.<ext>         hard links to the objects, for browsing
  index.json                           source id -> sha256 and entry, checked before any download
  sets/<name>.json                     lists of ids and sha256, built from sources.toml
  state.json                           progress of `wall pull`
"""

import json
import os
import re
import shutil
import tomllib
from pathlib import Path

LOCAL = "local"
DEFAULT_SOURCES = "sources.toml"
SHA_NAME = re.compile(r"^([0-9a-f]{64})(?:\.|$)")


def local_dir(root):
    return Path(root) / LOCAL


def inbox_dir(root):
    return local_dir(root) / "inbox"


def objects_dir(root):
    return local_dir(root) / "objects"


def sources_path(root, option=None):
    """The sources file to use: the option (relative to root, or absolute), else sources.toml."""
    return Path(root) / (option or DEFAULT_SOURCES)


def read_images(path):
    """The [[image]] entries of a sources file; a missing file has none."""
    path = Path(path)
    return tomllib.loads(path.read_text(encoding="utf-8")).get("image", []) if path.is_file() else []


def entry_dir(root, source, slug):
    return inbox_dir(root) / source / slug


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(part, path)


# ---------------------------------------------------------------- objects

def object_paths(root, sha, ext):
    folder = objects_dir(root) / sha[:2]
    return {
        "original": folder / f"{sha}.{ext}",
        "thumb": folder / f"{sha}.thumb.webp",
        "screen": folder / f"{sha}.screen.webp",
        "info": folder / f"{sha}.json",
    }


def object_info(root, sha):
    return read_json(objects_dir(root) / sha[:2] / f"{sha}.json")


def has_object(root, sha):
    info = object_info(root, sha)
    return bool(info) and object_paths(root, sha, info["ext"])["original"].is_file()


def entry_files(root, entry):
    """Paths of an entry's original and previews, resolved through the object store."""
    return object_paths(root, entry["sha256"], entry.get("ext", "jpg"))


def list_object_hashes(root):
    base = objects_dir(root)
    found = {}
    if base.is_dir():
        for path in base.glob("*/*"):
            match = SHA_NAME.match(path.name)
            if match and path.is_file():
                found.setdefault(match.group(1), []).append(path)
    return found


# ---------------------------------------------------------------- entries

def list_entries(root):
    entries = []
    base = inbox_dir(root)
    if not base.is_dir():
        return entries
    for meta_path in sorted(base.glob("*/*/meta.json")):
        meta = read_json(meta_path)
        if isinstance(meta, dict):
            meta = dict(meta)
            meta["dir"] = str(meta_path.parent)
            if not meta.get("name"):
                meta["name"] = meta_path.parent.name
                meta["_unnamed"] = True
            meta.setdefault("slug", meta_path.parent.name)
            meta.setdefault("source", meta_path.parent.parent.name)
            entries.append(meta)
    return entries


def find_entry(root, name):
    """By readable name, `<source>/<name>`, or the source's own slug (wallhaven-abc123)."""
    entries = list_entries(root)
    for keys in (
        lambda entry: (entry["name"], f"{entry['source']}/{entry['name']}"),
        lambda entry: (entry["slug"], f"{entry['source']}/{entry['slug']}"),
    ):
        matches = [entry for entry in entries if name in keys(entry)]
        if len(matches) == 1:
            return matches[0]
    return None


def write_entry(root, meta):
    saved = {key: value for key, value in meta.items() if key not in ("dir", "_unnamed")}
    if meta.get("_unnamed"):
        saved.pop("name", None)
    write_json_atomic(entry_dir(root, meta["source"], meta["name"]) / "meta.json", saved)


# ---------------------------------------------------------------- index

class Index:
    """local/index.json: {"ids": {key: {"sha256", "entry"} | {"skipped": reason}}}"""

    def __init__(self, root):
        self.path = local_dir(root) / "index.json"
        data = read_json(self.path, {})
        self.ids = data.get("ids", {}) if isinstance(data, dict) else {}

    def get(self, key):
        return self.ids.get(key)

    def set(self, key, value):
        if self.ids.get(key) != value:
            self.ids[key] = value
            self.save()

    def save(self):
        write_json_atomic(self.path, {"ids": self.ids})

    def forget_hashes(self, gone):
        self.ids = {key: value for key, value in self.ids.items() if value.get("sha256") not in gone}
        self.save()


# ---------------------------------------------------------------- sets, gc

def sets_dir(root):
    return local_dir(root) / "sets"


def referenced_hashes(root):
    hashes = {entry["sha256"] for entry in list_entries(root) if entry.get("sha256")}
    base = sets_dir(root)
    if base.is_dir():
        for path in base.glob("*.json"):
            data = read_json(path, {})
            hashes.update(image["sha256"] for image in data.get("images", []) if image.get("sha256"))
    return hashes


def unreferenced_objects(root):
    keep = referenced_hashes(root)
    return {sha: paths for sha, paths in list_object_hashes(root).items() if sha not in keep}


def remove_dir(path):
    shutil.rmtree(path, ignore_errors=True)
