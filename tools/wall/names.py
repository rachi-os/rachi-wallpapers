"""Readable names: <prefix>-<subject words>-<NNN>, lowercase ASCII."""

import re

from .errors import UsageError

CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y",
    "ь": "", "э": "e", "ю": "yu", "я": "ya", "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}
STOP_WORDS = frozenset(
    "a an and the of in on at to for with from by or is are as it its this that these those over under into "
    "wallpaper wallpapers background backgrounds image images photo photography picture hd uhd 4k 8k ultrawide "
    "simple pexels wallhaven pinterest pin free download desktop high resolution quality "
    "i v na s so iz za k po ili the".split()
)
MAX_WORDS = 6
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
GENERATED_TITLE = re.compile(r"^(wallhaven|pexels|pinterest|zastavok)\s+\w+$", re.IGNORECASE)


def transliterate(text):
    return "".join(CYRILLIC.get(char, char) for char in text.lower())


def words_of(text):
    words = []
    for word in re.findall(r"[a-z]+", transliterate(text or "")):
        if word not in STOP_WORDS and len(word) > 1 and word not in words:
            words.append(word)
    return words


def subject_words(title, tags=(), limit=MAX_WORDS):
    """Words from the title; when it yields none (or is a generated 'Wallhaven abc'), from the tags."""
    candidates = [] if (not title or GENERATED_TITLE.match(title.strip())) else words_of(title)
    if not candidates:
        for tag in tags or ():
            for word in words_of(tag):
                if word not in candidates:
                    candidates.append(word)
    return candidates[:limit] or ["image"]


def build_name(prefix, words, existing_names):
    """<prefix>-<words>-<NNN>; NNN runs on within the prefix, so every name stays unique."""
    prefix = (re.findall(r"[a-z]+", transliterate(prefix or "")) or ["image"])[0]
    pattern = re.compile(rf"^{re.escape(prefix)}-.*-(\d{{3,}})$")
    highest = max((int(match.group(1)) for name in existing_names if (match := pattern.match(name))), default=0)
    kept = [word for word in words if word != prefix] or words
    subject = "-".join(kept[:MAX_WORDS])
    return f"{prefix}-{subject}-{highest + 1:03d}"


def validate_name(name):
    if not NAME_PATTERN.match(name or ""):
        raise UsageError("a name is lowercase ASCII letters, digits and single hyphens")
    return name
