"""wall add --all-inbox: add every inbox entry not yet in any store's sources file, or a spread pick of them."""

from . import addentry, store, stores
from .errors import UsageError, WallError


def entry_genre(entry):
    return entry.get("genre") or entry["name"].split("-")[0]


def known_hashes(root):
    return {image.get("sha256") for item in stores.load_stores(root) for image in store.read_images(store.sources_path(root, item.sources))}


def eligible(root, store_config):
    """Inbox entries with their object, new to every store, and (open stores) of a known genre and size."""
    known = known_hashes(root)
    found = []
    for entry in store.list_entries(root):
        if not entry.get("sha256") or entry["sha256"] in known or not store.has_object(root, entry["sha256"]):
            continue
        if store_config.open_policy and (
            entry_genre(entry) not in addentry.GENRES or entry["width"] < addentry.MIN_SIZE[0] or entry["height"] < addentry.MIN_SIZE[1]
        ):
            continue
        found.append(entry)
    return found


def spread_by_genre(entries, count):
    """Round robin over genres in listing order: the first of each genre, then the second of each, and so on."""
    queues = {}
    for entry in entries:
        queues.setdefault(entry_genre(entry), []).append(entry)
    picked = []
    while len(picked) < count and any(queues.values()):
        for queue in queues.values():
            if queue and len(picked) < count:
                picked.append(queue.pop(0))
    return picked


def add_all(root, store_config, licence=None, owner_exception=None, pick=None, spread=None, dry_run=False):
    if pick is not None and pick < 1:
        raise UsageError("--pick must be at least 1")
    if spread and pick is None:
        raise UsageError("--spread needs --pick N")
    if pick is not None and spread != "genres":
        raise UsageError("--pick needs --spread genres")
    candidates = eligible(root, store_config)
    chosen = spread_by_genre(candidates, pick) if pick else candidates
    summary = {"store": store_config.name, "candidates": len(candidates), "picked": [entry["name"] for entry in chosen], "added": 0, "failed": [], "dry_run": dry_run}
    if dry_run:
        return summary
    for entry in chosen:
        try:
            addentry.add(root, entry["name"], entry_genre(entry), licence=licence, owner_exception=owner_exception, store_config=store_config)
            summary["added"] += 1
        except WallError as error:
            summary["failed"].append({"name": entry["name"], "error": error.message})
    return summary


def format_summary(summary):
    verb = "would add" if summary["dry_run"] else "added"
    lines = [f"  {name}" for name in summary["picked"]] if summary["dry_run"] else []
    lines += [f"failed {item['name']}: {item['error']}" for item in summary["failed"]]
    count = len(summary["picked"]) if summary["dry_run"] else summary["added"]
    lines.append(f"{verb} {count} of {summary['candidates']} new inbox entries to store {summary['store']}")
    return "\n".join(lines)
