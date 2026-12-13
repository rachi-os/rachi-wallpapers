"""Storage repositories: the [[store]] blocks of wall.toml.

A store is a GitHub repository whose releases hold the objects, plus the sources file listing its images.
`licences = "open"` is the ADR policy (open licences, permission, dated owner exceptions);
`licences = "any"` also lets an unknown licence in, for private stores. No [[store]] block means one built-in "public" store.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import UsageError

DEFAULT_NAME = "public"
VISIBILITIES = ("public", "private")
POLICIES = ("open", "any")


@dataclass(frozen=True)
class Store:
    name: str
    repo: str
    sources: str
    visibility: str = "public"
    licences: str = "open"

    @property
    def open_policy(self):
        return self.licences == "open"


BUILT_IN = Store(DEFAULT_NAME, "Reckeck/rachi-wallpapers", "sources.toml")


def parse_store(block):
    missing = [key for key in ("name", "repo", "sources") if not block.get(key)]
    if missing:
        raise UsageError(f"[[store]] needs {', '.join(missing)}")
    store = Store(block["name"], block["repo"], block["sources"], block.get("visibility", "public"), block.get("licences", "open"))
    if store.visibility not in VISIBILITIES:
        raise UsageError(f"store {store.name}: visibility must be one of {', '.join(VISIBILITIES)}")
    if store.licences not in POLICIES:
        raise UsageError(f"store {store.name}: licences must be one of {', '.join(POLICIES)}")
    if store.licences == "any" and store.visibility != "private":
        raise UsageError(f"store {store.name}: licences = \"any\" is only for private stores")
    return store


def load_stores(root):
    path = Path(root) / "wall.toml"
    blocks = tomllib.loads(path.read_text(encoding="utf-8")).get("store", []) if path.is_file() else []
    if not blocks:
        return [BUILT_IN]
    found = [parse_store(block) for block in blocks]
    names = [item.name for item in found]
    duplicate = next((name for name in names if names.count(name) > 1), None)
    if duplicate:
        raise UsageError(f"store {duplicate} is defined twice in wall.toml")
    return found


def get_store(root, name=None):
    found = load_stores(root)
    wanted = name or DEFAULT_NAME
    for item in found:
        if item.name == wanted:
            return item
    raise UsageError(f"unknown store {wanted}; one of: {', '.join(item.name for item in found)}")
