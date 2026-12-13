"""The content filter of `wall pull`: [filter] exclude_tags in wall.toml, matched against a source's tags."""

import re
import tomllib
from pathlib import Path

DEFAULT_EXCLUDE_TAGS = [
    "video game", "grand theft auto", "movie", "film still", "tv series", "star wars", "doctor who",
    "mass effect", "resident evil", "life is strange", "how to train your dragon",
    "tombstone", "gravestone", "graveyard", "graves", "cemetery", "skull", "creepy", "horror", "celebrity", "actress",
]


# Whole tags (not substrings): text and logos, flat gradients, toy and puzzle photos, beach postcards.
DEFAULT_EXCLUDE_EXACT_TAGS = [
    "logo", "windows logo", "windows 10", "windows 11", "typography", "text", "quote", "neon sign",
    "soft gradient", "solid color", "wavy lines", "plexus", "solar system",
    "toys", "action figures", "pokémon", "walter wick", "can you see what i see?",
    "seashells", "deck chairs", "religion", "death",
]

# Words of the title or the page address, for sources without tags (zastavok.net transliterates them).
DEFAULT_EXCLUDE_NAME_WORDS = [
    "plyazh", "pesok", "shezlong", "shezlongi", "tyulpany", "tyulpan", "sakura", "tsvetenie", "nadpis",
    "kladbishche", "cherep",
]


def _section(root):
    path = Path(root) / "wall.toml"
    if not path.is_file():
        return {}
    with open(path, "rb") as handle:
        return tomllib.load(handle).get("filter", {})


def load_exact_tags(root):
    section = _section(root)
    words = section.get("exclude_exact_tags", DEFAULT_EXCLUDE_EXACT_TAGS)
    return [str(word).lower() for word in words]


def load_name_words(root):
    section = _section(root)
    words = section.get("exclude_name_words", DEFAULT_EXCLUDE_NAME_WORDS)
    return [str(word).lower() for word in words]


def excluded_exact_tag(tags, exact_tags):
    """The first tag equal to one of the words, case-insensitively; else None."""
    wanted = set(exact_tags)
    for tag in tags or []:
        if str(tag).lower().strip() in wanted:
            return tag
    return None


def excluded_name_word(text, name_words):
    """The first word of the list found as a whole word in a title or address; else None."""
    words = set(re.split(r"[^0-9a-zа-яё]+", str(text or "").lower()))
    for word in name_words:
        if word in words:
            return word
    return None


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
