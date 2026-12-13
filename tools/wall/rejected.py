"""wall reject: the owner's "no" list. local/rejected.json remembers what was rejected so that pull never brings it back.

  local/rejected/<source>/<name>/meta.json   the moved inbox entry (objects stay in local/objects until `wall gc`)
  local/rejected.json                        one record per rejected image: source, slug, page_url, image_url,
                                             sha256, ahash, name, reason, rejected_at
"""

import shutil
from datetime import datetime, timezone

from . import imaging, library, store
from .errors import UsageError

RECORD_FIELDS = ("source", "slug", "page_url", "image_url", "sha256", "ahash", "name")


def records_path(root):
    return store.local_dir(root) / "rejected.json"


def rejected_dir(root):
    return store.local_dir(root) / "rejected"


def load_records(root):
    data = store.read_json(records_path(root), [])
    return [record for record in data if isinstance(record, dict)] if isinstance(data, list) else []


class Rejected:
    """The rejected images of a root, for the cheap checks of a download run."""

    def __init__(self, root):
        self.records = load_records(root)
        self.slugs = {(record.get("source"), record.get("slug")) for record in self.records}
        self.shas = {record["sha256"] for record in self.records if record.get("sha256")}
        self.hashes = [int(record["ahash"], 16) for record in self.records if record.get("ahash")]

    def has_slug(self, source, slug):
        return (source, slug) in self.slugs

    def has_sha(self, sha):
        return sha in self.shas

    def near(self, ahash, distance):
        return any(imaging.hamming(ahash, other) <= distance for other in self.hashes)


def read_names(path):
    """One name per line, the first tab-separated column; blank and `#` lines are ignored."""
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        raise UsageError(f"cannot read {path}: {error.strerror}") from error
    names = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name = line.split("\t", 1)[0].strip()
        if name:
            names.append(name)
    return names


def reject(root, names, reason="", dry_run=False):
    """Move inbox entries to local/rejected and record them. Unknown names are reported and skipped."""
    done, unknown, seen = [], [], set()
    index = store.Index(root)
    records = load_records(root)
    for name in names:
        entry = store.find_entry(root, name)
        if not entry:
            if name not in unknown:
                unknown.append(name)
            continue
        full = f"{entry['source']}/{entry['name']}"
        if full in seen:
            continue
        seen.add(full)
        target = rejected_dir(root) / entry["source"] / entry["name"]
        if target.exists():
            unknown.append(f"{name} (local/rejected/{full} already exists)")
            continue
        done.append(full)
        if dry_run:
            continue
        record = {key: entry.get(key) for key in RECORD_FIELDS}
        record["reason"] = reason
        record["rejected_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        records = [old for old in records if (old.get("source"), old.get("slug")) != (record["source"], record["slug"])]
        records.append(record)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(entry["dir"], str(target))
        index.ids = {key: value for key, value in index.ids.items() if value.get("entry") != full}
        for other in store.list_entries(root):
            if full in other.get("also_from", []):
                other["also_from"] = [item for item in other["also_from"] if item != full]
                if not other["also_from"]:
                    del other["also_from"]
                store.write_entry(root, other)
    if done and not dry_run:
        store.write_json_atomic(records_path(root), records)
        index.save()
        library.rebuild(root)
    return {"rejected": done, "unknown": unknown, "dry_run": dry_run}
