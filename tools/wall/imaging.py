"""ImageMagick helpers: sniff, identify, previews, average hash. Colours are not computed here."""

import re
import subprocess

from .errors import NotFoundError

MAGICK_TIMEOUT = 120
MAGIC = (
    (b"\xff\xd8\xff", "jpg", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png", "png"),
    (b"GIF87a", "gif", "gif"),
    (b"GIF89a", "gif", "gif"),
)


def sniff(path):
    """Return (extension, magick coder) from the first bytes, or raise. Only these formats are kept."""
    with open(path, "rb") as handle:
        head = handle.read(16)
    for prefix, extension, coder in MAGIC:
        if head.startswith(prefix):
            return extension, coder
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "webp"
    raise NotFoundError("downloaded file is not a JPEG, PNG, WebP or GIF image")


def _magick(arguments):
    try:
        done = subprocess.run(
            ["magick", *arguments], capture_output=True, text=True, timeout=MAGICK_TIMEOUT, check=False
        )
    except FileNotFoundError as error:
        raise NotFoundError("ImageMagick `magick` is not installed") from error
    except subprocess.TimeoutExpired as error:
        raise NotFoundError("ImageMagick timed out on the image") from error
    if done.returncode != 0:
        raise NotFoundError(f"ImageMagick rejected the image: {done.stderr.strip()[:200]}")
    return done.stdout


def identify(path, coder):
    out = _magick(["identify", "-format", "%w %h", f"{coder}:{path}[0]"])
    width, height = out.split()[:2]
    return int(width), int(height)


def make_preview(path, coder, destination, width, quality):
    _magick([f"{coder}:{path}[0]", "-auto-orient", "-resize", f"{width}x>", "-quality", str(quality), destination])


def average_hash(path):
    """8x8 average hash as an int of 64 bits."""
    return _hash_from_pixels(_pixels8(path))


def _pixels8(path):
    out = _magick([path, "-auto-orient", "-resize", "8x8!", "-colorspace", "Gray", "-depth", "8", "txt:-"])
    values = []
    for line in out.splitlines()[1:]:
        match = re.search(r"\(\s*(\d+)(?:[,)])", line)
        if match:
            values.append(int(match.group(1)))
    if len(values) != 64:
        raise NotFoundError("could not compute the average hash")
    return values


def _hash_from_pixels(values):
    mean = sum(values) / len(values)
    bits = 0
    for value in values:
        bits = (bits << 1) | (1 if value >= mean else 0)
    return bits


def hamming(first, second):
    return bin(first ^ second).count("1")
