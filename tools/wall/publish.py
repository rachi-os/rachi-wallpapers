"""wall publish: upload the objects of sources.toml entries to the objects-<hex> releases.

Only images listed in sources.toml are uploaded (a licence or the author's permission is on record).
Existing assets are never overwritten: a name already in the release is skipped when GitHub's `digest`
equals the expected sha256, and stops the run when it does not.

`gh` is reached only through a runner, a callable taking the argument list and returning
(returncode, stdout, stderr), so tests inject a fake one.
"""

import hashlib
import json
import subprocess
import time
import tomllib
from pathlib import Path

from . import net, store
from .errors import NetworkError, NotFoundError, WallError

REPO = "Reckeck/rachi-wallpapers"
API_HOST = "api.github.com"
RELEASE_NOTES = "content-addressed wallpaper objects"
UPLOAD_PAUSE_SECONDS = 1.0


class DigestMismatch(WallError):
    code = 1


def gh_runner(args):
    done = subprocess.run(["gh", *args], capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def release_tag(sha):
    return f"objects-{sha[0]}"


def plan(root, verify=file_sha256):
    """The files to publish: one item per sources.toml image (not withdrawn), original then screen preview."""
    sources = Path(root) / "sources.toml"
    images = tomllib.loads(sources.read_text(encoding="utf-8")).get("image", []) if sources.is_file() else []
    items = []
    seen = set()
    for image in images:
        sha = image.get("sha256")
        if not sha or image.get("withdrawn") or sha in seen:
            continue
        seen.add(sha)
        info = store.object_info(root, sha)
        if not info:
            raise NotFoundError(f"{image.get('id', sha)}: object {sha} is not in local/objects")
        paths = store.object_paths(root, sha, info["ext"])
        original, screen = paths["original"], paths["screen"]
        for path in (original, screen):
            if not path.is_file():
                raise NotFoundError(f"{image.get('id', sha)}: {path.name} is missing from local/objects")
        actual = verify(original)
        if actual != sha:
            raise DigestMismatch(f"{image.get('id', sha)}: local {original.name} hashes to {actual}, not {sha}")
        items.append({"tag": release_tag(sha), "name": original.name, "path": original, "sha256": sha})
        items.append({"tag": release_tag(sha), "name": screen.name, "path": screen, "sha256": verify(screen)})
    return items


class Publisher:
    def __init__(self, runner=gh_runner, throttle=None, repo=REPO):
        self.runner = runner
        self.throttle = throttle or net.Throttle()
        self.repo = repo
        self.created = set()
        self._assets = {}

    def _gh(self, args):
        self.throttle.wait(API_HOST)
        return self.runner(args)

    def assets(self, tag):
        """name -> digest ('sha256:<hex>' or None) of a release, or None when the release does not exist."""
        if tag in self._assets:
            return self._assets[tag]
        code, out, err = self._gh(["api", f"repos/{self.repo}/releases/tags/{tag}", "--jq", ".id"])
        if code != 0:
            if "404" in err or "Not Found" in err:
                self._assets[tag] = None
                return None
            raise NetworkError(f"gh api release {tag}: {err.strip() or 'failed'}")
        code, out, err = self._gh(["api", "--paginate", f"repos/{self.repo}/releases/{out.strip()}/assets?per_page=100", "--jq", ".[] | {name, digest}"])
        if code != 0:
            raise NetworkError(f"gh api assets of {tag}: {err.strip() or 'failed'}")
        found = {}
        for line in out.splitlines():
            if line.strip():
                row = json.loads(line)
                found[row["name"]] = row.get("digest")
        self._assets[tag] = found
        return found

    def create_release(self, tag):
        code, _, err = self._gh(["release", "create", tag, "--repo", self.repo, "--title", tag, "--notes", RELEASE_NOTES, "--latest=false"])
        if code != 0:
            raise NetworkError(f"gh release create {tag}: {err.strip() or 'failed'}")
        self.created.add(tag)
        self._assets[tag] = {}

    def upload(self, tag, path):
        code, _, err = self._gh(["release", "upload", tag, str(path), "--repo", self.repo])
        if code != 0:
            raise NetworkError(f"gh release upload {tag} {Path(path).name}: {err.strip() or 'failed'}")


def decide(publisher, items):
    """Split items into upload / skip by what the releases hold. Raises DigestMismatch before anything is sent."""
    actions = []
    missing_releases = []
    for item in items:
        existing = publisher.assets(item["tag"])
        if existing is None:
            if item["tag"] not in missing_releases:
                missing_releases.append(item["tag"])
            actions.append({**item, "action": "upload"})
        elif item["name"] in existing:
            digest = existing[item["name"]]
            if digest != f"sha256:{item['sha256']}":
                raise DigestMismatch(f"{item['tag']}/{item['name']}: release has digest {digest}, expected sha256:{item['sha256']}; not overwriting")
            actions.append({**item, "action": "skip"})
        else:
            actions.append({**item, "action": "upload"})
    return actions, missing_releases


def publish(root, dry_run=False, runner=gh_runner, throttle=None, sleep=None, verify=file_sha256):
    pause = sleep or time.sleep
    items = plan(root, verify)
    publisher = Publisher(runner, throttle or net.Throttle(net.load_config(root)))
    actions, missing_releases = decide(publisher, items)
    summary = {
        "dry_run": dry_run,
        "releases_to_create": missing_releases,
        "upload": [{"release": item["tag"], "name": item["name"]} for item in actions if item["action"] == "upload"],
        "skip": [{"release": item["tag"], "name": item["name"]} for item in actions if item["action"] == "skip"],
    }
    if dry_run:
        return summary
    for tag in missing_releases:
        publisher.create_release(tag)
    first = True
    for item in actions:
        if item["action"] != "upload":
            continue
        if not first:
            pause(UPLOAD_PAUSE_SECONDS)
        first = False
        publisher.upload(item["tag"], item["path"])
    return summary


def format_summary(summary):
    verb = "would" if summary["dry_run"] else "did"
    lines = [f"{verb} create release {tag}" for tag in summary["releases_to_create"]]
    lines += [f"{verb} upload {item['release']}/{item['name']}" for item in summary["upload"]]
    lines += [f"skip   {item['release']}/{item['name']} (already there, digest matches)" for item in summary["skip"]]
    lines.append(f"{len(summary['upload'])} to upload, {len(summary['skip'])} skipped, {len(summary['releases_to_create'])} release(s) to create")
    return "\n".join(lines)
