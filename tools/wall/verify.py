"""wall verify: read-only checks of sources.toml, for CI.

--licences  every entry (not withdrawn) carries an allowed licence with its credit.
--releases  every entry's sha256 equals the GitHub `digest` of its asset in the objects-<hex> release.
            Nothing is downloaded: a missing asset is reported, a differing digest is an error.
--sample    N random entries are downloaded again from their original source and hashed.

Nothing here writes to a release, to sources.toml or to local/. `gh` and the downloads are injected.
"""

import hashlib
import random
import re
import tempfile
import tomllib
from datetime import date
from pathlib import Path

from . import publish
from .errors import EXIT_NETWORK, EXIT_OK, NetworkError, NotFoundError, UsageError, WallError

EXIT_PROBLEM = 1
OPEN_LICENCES = ("CC0-1.0", "PDM-1.0")
CC_BY = re.compile(r"CC-BY-\d\.\d")
SCREEN_SUFFIX = ".screen.webp"


def active_images(root):
    path = Path(root) / "sources.toml"
    images = tomllib.loads(path.read_text(encoding="utf-8")).get("image", []) if path.is_file() else []
    return [image for image in images if not image.get("withdrawn")]


def label(image):
    return image.get("id") or image.get("sha256", "?")


def licence_problem(image):
    licence = image.get("licence", "")
    author = (image.get("author") or "").strip()
    if licence in OPEN_LICENCES:
        return None
    if CC_BY.fullmatch(licence):
        return None if author else f"{licence} needs the author"
    if licence == "permission":
        if not author:
            return "permission needs the author"
        try:
            date.fromisoformat(str(image.get("permission_date", "")))
        except ValueError:
            return "permission needs permission_date (YYYY-MM-DD)"
        return None
    return f"licence {licence!r} is not allowed (CC0-1.0, PDM-1.0, CC-BY-x.y with author, or permission with author and date)"


def check_licences(root):
    images = active_images(root)
    problems = [{"id": label(image), "problem": text} for image in images if (text := licence_problem(image))]
    return {"checked": len(images), "forbidden": problems}


def check_releases(root, publisher):
    images = active_images(root)
    ok, missing, mismatched = [], [], []
    for image in images:
        sha = image.get("sha256")
        if not sha:
            mismatched.append({"id": label(image), "problem": "entry has no sha256"})
            continue
        assets = publisher.assets(publish.release_tag(sha))
        names = [name for name in (assets or {}) if name.startswith(f"{sha}.") and not name.endswith(SCREEN_SUFFIX)]
        if not names:
            missing.append({"id": label(image), "release": publish.release_tag(sha), "sha256": sha})
            continue
        digest = assets[names[0]]
        if digest == f"sha256:{sha}":
            ok.append(label(image))
        else:
            mismatched.append({"id": label(image), "release": publish.release_tag(sha), "asset": names[0], "digest": digest, "expected": f"sha256:{sha}"})
    return {"checked": len(images), "ok": len(ok), "missing": missing, "mismatched": mismatched}


def download_sha256(fetcher, source):
    """Resolve the entry's source page like `wall fetch` does and hash the image behind it, writing only to a temp dir."""
    item = fetcher.resolve(source)
    last_error = None
    with tempfile.TemporaryDirectory(prefix="wall-verify-") as folder:
        part = Path(folder) / "image.part"
        for url in [item.image_url, *item.fallback_urls]:
            try:
                fetcher.http.download(url, str(part))
                return publish.file_sha256(part)
            except NotFoundError as error:
                last_error = error
    raise last_error


def check_sample(root, count, seed, hasher):
    images = [image for image in active_images(root) if image.get("sha256")]
    chosen = random.Random(seed).sample(images, min(count, len(images)))
    matched, mismatched, failed = [], [], []
    for image in chosen:
        source = image.get("source")
        if not source:
            failed.append({"id": label(image), "error": "entry has no source"})
            continue
        try:
            actual = hasher(source)
        except WallError as error:
            failed.append({"id": label(image), "error": error.message})
            continue
        if actual == image["sha256"]:
            matched.append(label(image))
        else:
            mismatched.append({"id": label(image), "source": source, "expected": image["sha256"], "actual": actual})
    return {"requested": count, "checked": len(chosen), "matched": len(matched), "mismatched": mismatched, "failed": failed}


def exit_code(report):
    licences, releases, sample = report.get("licences"), report.get("releases"), report.get("sample")
    if (licences and licences["forbidden"]) or (releases and releases["mismatched"]) or (sample and sample["mismatched"]):
        return EXIT_PROBLEM
    if sample and sample["failed"]:
        return EXIT_NETWORK
    return EXIT_OK


def run(root, licences=False, releases=False, sample=None, seed=None, publisher=None, hasher=None):
    if not (licences or releases or sample):
        raise UsageError("verify needs --licences, --releases or --sample N")
    if sample is not None and sample < 1:
        raise UsageError("--sample must be at least 1")
    report = {}
    if licences:
        report["licences"] = check_licences(root)
    if releases:
        report["releases"] = check_releases(root, publisher or publish.Publisher())
    if sample:
        report["sample"] = check_sample(root, sample, seed, hasher)
    report["ok"] = exit_code(report) == EXIT_OK
    return report


def format_report(report):
    lines = []
    if "licences" in report:
        part = report["licences"]
        lines += [f"forbidden {item['id']}: {item['problem']}" for item in part["forbidden"]]
        lines.append(f"licences: {part['checked']} checked, {len(part['forbidden'])} forbidden")
    if "releases" in report:
        part = report["releases"]
        lines += [f"missing   {item['release']}/{item['sha256']}.* ({item['id']}): not uploaded yet" for item in part["missing"]]
        lines += [f"mismatch  {item['id']}: {item.get('digest') or item['problem']}" for item in part["mismatched"]]
        lines.append(f"releases: {part['checked']} checked, {part['ok']} match, {len(part['missing'])} missing, {len(part['mismatched'])} mismatched")
    if "sample" in report:
        part = report["sample"]
        lines += [f"mismatch  {item['id']}: source gives {item['actual']}, expected {item['expected']}" for item in part["mismatched"]]
        lines += [f"failed    {item['id']}: {item['error']}" for item in part["failed"]]
        lines.append(f"sample: {part['checked']} of {part['requested']} checked, {part['matched']} match, {len(part['mismatched'])} mismatched, {len(part['failed'])} failed")
    lines.append("ok" if report["ok"] else "not ok")
    return "\n".join(lines)
