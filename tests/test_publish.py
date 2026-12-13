import json
import tempfile
import unittest
from pathlib import Path

import support
from wall import net, publish, store
from wall.errors import NotFoundError

REPO = "repos/rachi-os/rachi-wallpapers"


class FakeGh:
    """A fake `gh`: releases = {tag: {asset name: digest}}; records every call."""

    def __init__(self, releases=None):
        self.releases = {tag: dict(assets) for tag, assets in (releases or {}).items()}
        self.calls = []
        self.uploaded = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[0] == "api" and "/releases/tags/" in args[1]:
            tag = args[1].rsplit("/", 1)[1]
            if tag not in self.releases:
                return 1, "", "gh: Not Found (HTTP 404)"
            return 0, f"id-{tag}\n", ""
        if args[0] == "api" and args[1] == "--paginate":
            tag = args[2].split("/releases/id-")[1].split("/")[0]
            rows = [json.dumps({"name": name, "digest": digest}) for name, digest in self.releases[tag].items()]
            return 0, "\n".join(rows) + "\n", ""
        if args[:2] == ["release", "create"]:
            self.releases[args[2]] = {}
            return 0, "", ""
        if args[:2] == ["release", "upload"]:
            self.uploaded.append((args[2], Path(args[3]).name))
            self.releases[args[2]][Path(args[3]).name] = None
            return 0, "", ""
        return 1, "", "unexpected " + " ".join(args)


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.root = support.temp_root()
        self.addCleanup(support.remove, self.root)
        self.sleeps = []
        self.throttle = net.Throttle(sleep=lambda seconds: None, clock=lambda: 0.0)
        self.entries = []

    def add_object(self, content, listed=True, ext="jpg"):
        import hashlib

        sha = hashlib.sha256(content).hexdigest()
        paths = store.object_paths(self.root, sha, ext)
        paths["original"].parent.mkdir(parents=True, exist_ok=True)
        paths["original"].write_bytes(content)
        paths["screen"].write_bytes(b"screen-" + content)
        store.write_json_atomic(paths["info"], {"ext": ext})
        if listed:
            self.entries.append(f'[[image]]\nid = "minimal-{len(self.entries) + 1:03d}"\nsha256 = "{sha}"\n')
            (self.root / "sources.toml").write_text("\n".join(self.entries), encoding="utf-8")
        return sha, paths

    def run_publish(self, gh, dry_run=False):
        return publish.publish(self.root, dry_run=dry_run, runner=gh, throttle=self.throttle, sleep=self.sleeps.append)

    def digest(self, path):
        return "sha256:" + publish.file_sha256(path)

    def test_skips_existing_assets(self):
        sha, paths = self.add_object(b"one")
        gh = FakeGh({publish.release_tag(sha): {paths["original"].name: f"sha256:{sha}", paths["screen"].name: self.digest(paths["screen"])}})
        summary = self.run_publish(gh)
        self.assertEqual(gh.uploaded, [])
        self.assertEqual(len(summary["skip"]), 2)
        self.assertEqual(summary["upload"], [])

    def test_uploads_only_what_is_missing(self):
        sha, paths = self.add_object(b"one")
        gh = FakeGh({publish.release_tag(sha): {paths["original"].name: f"sha256:{sha}"}})
        self.run_publish(gh)
        self.assertEqual(gh.uploaded, [(publish.release_tag(sha), paths["screen"].name)])

    def test_digest_mismatch_stops_and_uploads_nothing(self):
        sha, paths = self.add_object(b"one")
        other, other_paths = self.add_object(b"two")
        gh = FakeGh({publish.release_tag(sha): {paths["original"].name: "sha256:" + "0" * 64}, publish.release_tag(other): {}})
        with self.assertRaises(publish.DigestMismatch):
            self.run_publish(gh)
        self.assertEqual(gh.uploaded, [])

    def test_missing_digest_stops(self):
        sha, paths = self.add_object(b"one")
        gh = FakeGh({publish.release_tag(sha): {paths["original"].name: None}})
        with self.assertRaises(publish.DigestMismatch):
            self.run_publish(gh)

    def test_only_sources_toml_entries_are_uploaded(self):
        sha, _ = self.add_object(b"listed")
        stray, _ = self.add_object(b"stray", listed=False)
        gh = FakeGh({publish.release_tag(sha): {}, publish.release_tag(stray): {}})
        self.run_publish(gh)
        self.assertTrue(gh.uploaded)
        self.assertTrue(all(name.startswith(sha) for _, name in gh.uploaded))

    def test_missing_release_created_once(self):
        shas = []
        while len(shas) < 2:
            sha, _ = self.add_object(f"content-{len(self.entries)}".encode())
            shas.append(sha)
        tags = {publish.release_tag(sha) for sha in shas}
        gh = FakeGh()
        self.run_publish(gh)
        creates = [call[2] for call in gh.calls if call[:2] == ["release", "create"]]
        self.assertEqual(sorted(creates), sorted(tags))
        self.assertEqual(len(creates), len(set(creates)))
        create = next(call for call in gh.calls if call[:2] == ["release", "create"])
        self.assertIn("--latest=false", create)
        self.assertEqual(len(gh.uploaded), 4)

    def test_dry_run_changes_nothing(self):
        self.add_object(b"one")
        gh = FakeGh()
        summary = self.run_publish(gh, dry_run=True)
        self.assertEqual(len(summary["upload"]), 2)
        self.assertEqual(len(summary["releases_to_create"]), 1)
        self.assertFalse([call for call in gh.calls if call[0] == "release"])

    def test_local_hash_is_verified(self):
        sha, paths = self.add_object(b"one")
        paths["original"].write_bytes(b"tampered")
        gh = FakeGh({publish.release_tag(sha): {}})
        with self.assertRaises(publish.DigestMismatch):
            self.run_publish(gh)
        self.assertEqual(gh.uploaded, [])

    def test_missing_object_is_an_error(self):
        (self.root / "sources.toml").write_text('[[image]]\nid = "a-001"\nsha256 = "' + "a" * 64 + '"\n', encoding="utf-8")
        with self.assertRaises(NotFoundError):
            self.run_publish(FakeGh())

    def test_pause_between_uploads(self):
        self.add_object(b"one")
        self.run_publish(FakeGh())
        self.assertEqual(self.sleeps, [1.0])


if __name__ == "__main__":
    unittest.main()
