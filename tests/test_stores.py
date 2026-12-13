import hashlib
import tomllib
import unittest

import support
from test_publish import FakeGh
from wall import addentry, bulkadd, cli, publish, net, store, stores, verify
from wall.errors import NotFoundError, UsageError

PRIVATE = '[[store]]\nname = "private"\nrepo = "Reckeck/x-private"\nsources = "local/sources-private.toml"\nvisibility = "private"\nlicences = "any"\n'
PUBLIC = '[[store]]\nname = "public"\nrepo = "Reckeck/x"\nsources = "sources.toml"\n'


class StoreBase(unittest.TestCase):
    def setUp(self):
        self.root = support.temp_root()
        self.addCleanup(support.remove, self.root)
        self.count = 0

    def configure(self, *blocks):
        (self.root / "wall.toml").write_text("\n".join(blocks), encoding="utf-8")

    def inbox(self, name, genre, size=(4000, 2200), author="Ann"):
        self.count += 1
        content = f"image-{self.count}".encode()
        sha = hashlib.sha256(content).hexdigest()
        paths = store.object_paths(self.root, sha, "jpg")
        paths["original"].parent.mkdir(parents=True, exist_ok=True)
        paths["original"].write_bytes(content)
        store.write_json_atomic(paths["info"], {"ext": "jpg"})
        store.write_entry(self.root, {
            "source": "wallhaven", "name": name, "slug": f"wallhaven-{self.count}", "page_url": f"https://example.org/{self.count}",
            "title": name, "author": author, "width": size[0], "height": size[1], "sha256": sha, "ext": "jpg", "licence": "unknown", "genre": genre,
        })
        return sha


class StoreConfigTests(StoreBase):
    def test_default_is_the_built_in_public_store(self):
        chosen = stores.get_store(self.root)
        self.assertEqual((chosen.name, chosen.repo, chosen.sources, chosen.open_policy), ("public", "rachi-os/rachi-wallpapers", "sources.toml", True))

    def test_blocks_are_read_and_default_is_public(self):
        self.configure(PUBLIC, PRIVATE)
        self.assertEqual(stores.get_store(self.root).repo, "Reckeck/x")
        private = stores.get_store(self.root, "private")
        self.assertEqual((private.visibility, private.open_policy, private.sources), ("private", False, "local/sources-private.toml"))

    def test_local_stores_add_to_the_shared_ones_and_stay_out_of_wall_toml(self):
        self.configure(PUBLIC)
        (self.root / "local").mkdir(exist_ok=True)
        (self.root / "local" / "stores.toml").write_text(PRIVATE, encoding="utf-8")
        self.assertEqual([item.name for item in stores.load_stores(self.root)], ["public", "private"])
        self.assertNotIn("private", (self.root / "wall.toml").read_text(encoding="utf-8"))
        (self.root / "local" / "stores.toml").write_text(PUBLIC, encoding="utf-8")
        with self.assertRaises(UsageError):
            stores.load_stores(self.root)

    def test_unknown_duplicate_and_bad_stores_are_usage_errors(self):
        self.configure(PUBLIC, PRIVATE)
        with self.assertRaises(UsageError):
            stores.get_store(self.root, "nope")
        self.assertEqual(cli.main(["verify", "--licences", "--store", "nope"]), 2)
        self.configure(PUBLIC, PUBLIC)
        with self.assertRaises(UsageError):
            stores.load_stores(self.root)
        self.configure('[[store]]\nname = "a"\nrepo = "o/a"\n')
        with self.assertRaises(UsageError):
            stores.load_stores(self.root)
        self.configure(PUBLIC.replace('sources.toml"', 'sources.toml"\nlicences = "any"'))
        with self.assertRaises(UsageError):
            stores.load_stores(self.root)

    def test_repo_wall_toml_names_only_this_repository(self):
        blocks = stores.read_blocks(support.ROOT / "wall.toml")
        self.assertEqual([block["name"] for block in blocks], ["public"])
        self.assertEqual(blocks[0]["repo"], stores.BUILT_IN.repo)


class OwnerExceptionTests(StoreBase):
    def write(self, extra):
        block = f'[[image]]\nid = "a-1"\nlicence = "unknown"\nauthor = "Ann"\nsource = "https://example.org/1"\nsha256 = "{"a" * 64}"\n{extra}\n'
        (self.root / "sources.toml").write_text(block, encoding="utf-8")

    def test_unknown_without_exception_is_forbidden(self):
        self.write("")
        self.assertEqual(len(verify.check_licences(self.root)["forbidden"]), 1)

    def test_exception_is_accepted_and_counted_separately(self):
        self.write('exception = "owner"\nexception_date = "2026-12-13"')
        report = verify.check_licences(self.root)
        self.assertEqual((report["forbidden"], report["owner_exceptions"]), ([], 1))
        self.assertIn("1 owner exceptions", verify.format_report(verify.run(self.root, licences=True)))

    def test_exception_needs_a_date(self):
        self.write('exception = "owner"')
        self.assertEqual(len(verify.check_licences(self.root)["forbidden"]), 1)

    def test_any_policy_accepts_unknown(self):
        self.write("")
        self.assertEqual(verify.check_licences(self.root, open_policy=False)["forbidden"], [])

    def test_add_writes_the_exception_with_author_and_source(self):
        self.inbox("landscape-one", "landscape")
        result = addentry.add(self.root, "landscape-one", "landscape", owner_exception="2026-12-13")
        image = tomllib.loads((self.root / "sources.toml").read_text(encoding="utf-8"))["image"][0]
        self.assertEqual((image["licence"], image["exception"], image["exception_date"]), ("unknown", "owner", "2026-12-13"))
        self.assertEqual((image["author"], image["source"]), ("Ann", "https://example.org/1"))
        self.assertTrue(verify.run(self.root, licences=True)["ok"])
        self.assertEqual(result["store"], "public")

    def test_add_refuses_unknown_without_exception_and_bad_dates(self):
        self.inbox("landscape-one", "landscape")
        with self.assertRaises(NotFoundError):
            addentry.add(self.root, "landscape-one", "landscape", licence="unknown")
        with self.assertRaises(UsageError):
            addentry.add(self.root, "landscape-one", "landscape", owner_exception="13.12.2026")
        with self.assertRaises(UsageError):
            addentry.add(self.root, "landscape-one", "landscape", licence="CC0-1.0", owner_exception="2026-12-13")


class PrivateStoreTests(StoreBase):
    def setUp(self):
        super().setUp()
        self.configure(PUBLIC, PRIVATE)
        self.private = stores.get_store(self.root, "private")

    def test_private_add_takes_unknown_any_genre_any_size(self):
        self.inbox("cyberpunk-one", "cyberpunk", size=(1000, 500))
        addentry.add(self.root, "cyberpunk-one", "cyberpunk", licence="unknown", store_config=self.private)
        image = tomllib.loads((self.root / "local" / "sources-private.toml").read_text(encoding="utf-8"))["image"][0]
        self.assertEqual((image["id"], image["licence"]), ("cyberpunk-001", "unknown"))
        self.assertNotIn("exception", image)
        self.assertFalse((self.root / "sources.toml").read_text(encoding="utf-8").count("[[image]]"))

    def test_verify_with_private_store_ignores_the_public_file(self):
        self.inbox("cyberpunk-one", "cyberpunk")
        addentry.add(self.root, "cyberpunk-one", "cyberpunk", licence="unknown", store_config=self.private)
        self.assertTrue(verify.run(self.root, licences=True, store=self.private)["ok"])

    def test_publish_uses_the_store_sources_and_repo(self):
        sha = self.inbox("cyberpunk-one", "cyberpunk")
        paths = store.object_paths(self.root, sha, "jpg")
        paths["screen"].write_bytes(b"screen")
        addentry.add(self.root, "cyberpunk-one", "cyberpunk", licence="unknown", store_config=self.private)
        gh = FakeGh()
        throttle = net.Throttle(sleep=lambda seconds: None, clock=lambda: 0.0)
        summary = publish.publish(self.root, dry_run=True, runner=gh, throttle=throttle, sources=self.private.sources, repo=self.private.repo)
        self.assertEqual(len(summary["upload"]), 2)
        self.assertTrue(all(f"repos/{self.private.repo}/" in call[1] for call in gh.calls if call[0] == "api"))
        self.assertEqual(publish.publish(self.root, dry_run=True, runner=FakeGh(), throttle=throttle)["upload"], [])


class BulkAddTests(StoreBase):
    def setUp(self):
        super().setUp()
        self.configure(PUBLIC, PRIVATE)
        for name, genre in [("landscape-a", "landscape"), ("landscape-b", "landscape"), ("landscape-c", "landscape"), ("night-a", "night"), ("night-b", "night"), ("space-a", "space"), ("unlisted-a", "unlisted")]:
            self.inbox(name, genre)
        self.inbox("minimal-small", "minimal", size=(800, 600))

    def test_pick_spreads_round_robin_over_genres_deterministically(self):
        public = stores.get_store(self.root)
        first = bulkadd.add_all(self.root, public, owner_exception="2026-12-13", pick=5, spread="genres", dry_run=True)
        self.assertEqual(first["picked"], ["landscape-a", "night-a", "space-a", "landscape-b", "night-b"])
        self.assertEqual(first, bulkadd.add_all(self.root, public, owner_exception="2026-12-13", pick=5, spread="genres", dry_run=True))
        self.assertFalse((self.root / "sources.toml").read_text(encoding="utf-8").count("[[image]]"))

    def test_public_pick_writes_exceptions_and_verify_stays_green(self):
        public = stores.get_store(self.root)
        summary = bulkadd.add_all(self.root, public, owner_exception="2026-12-13", pick=4, spread="genres")
        self.assertEqual((summary["added"], summary["failed"]), (4, []))
        report = verify.run(self.root, licences=True)
        self.assertEqual((report["ok"], report["licences"]["owner_exceptions"]), (True, 4))

    def test_private_takes_everything_not_in_any_store(self):
        public = stores.get_store(self.root)
        bulkadd.add_all(self.root, public, owner_exception="2026-12-13", pick=3, spread="genres")
        private = stores.get_store(self.root, "private")
        summary = bulkadd.add_all(self.root, private, licence="unknown")
        self.assertEqual((summary["candidates"], summary["added"]), (5, 5))
        again = bulkadd.add_all(self.root, private, licence="unknown", dry_run=True)
        self.assertEqual(again["picked"], [])

    def test_option_errors(self):
        public = stores.get_store(self.root)
        for kwargs in ({"pick": 0, "spread": "genres"}, {"spread": "genres"}, {"pick": 3}):
            with self.assertRaises(UsageError):
                bulkadd.add_all(self.root, public, **kwargs)
