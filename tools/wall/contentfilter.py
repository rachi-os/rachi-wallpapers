"""The content filter of `wall pull`: [filter] exclude_tags in wall.toml, matched against a source's tags."""

import tomllib
from pathlib import Path

DEFAULT_EXCLUDE_TAGS = [
    "video game", "grand theft auto", "movie", "film still", "tv series", "star wars", "doctor who",
    "mass effect", "resident evil", "life is strange", "how to train your dragon",
    "tombstone", "gravestone", "graveyard", "graves", "cemetery", "skull", "creepy", "horror", "celebrity", "actress",
]


def load_exclude_tags(root):
    """wall.toml `[filter] exclude_tags`, else the default list; an empty list turns the filter off."""
    path = Path(root) / "wall.toml"
    if path.is_file():
        with open(path, "rb") as handle:
            section = tomllib.load(handle).get("filter", {})
        if "exclude_tags" in section:
            return [str(tag).lower() for tag in section["exclude_tags"]]
    return list(DEFAULT_EXCLUDE_TAGS)


def excluded_tag(tags, exclude_tags):
    """The first (tag, excluded word) pair where the tag contains the word, case-insensitively; else None."""
    for tag in tags or []:
        lowered = str(tag).lower()
        for word in exclude_tags:
            if word and word in lowered:
                return tag, word
    return None
