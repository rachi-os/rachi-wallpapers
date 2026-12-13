import os
import unittest
from unittest import mock

import support
from support import FakeHttp, fixture, make_image
from wall import library, names, sets, store
from wall.errors import UsageError
from wall.fetch import Fetcher


class NameTests(unittest.TestCase):
    def test_subject_from_title_drops_stop_words_and_numbers(self):
        words = names.subject_words("The Misty Mountains of 2024 over a Lake, 4K wallpaper")
        self.assertEqual(words, ["misty", "mountains", "lake"])

    def test_cyrillic_is_transliterated(self):
        self.assertEqual(names.subject_words("озеро, горы, ночной город"), ["ozero", "gory", "nochnoy", "gorod"])
        self.assertEqual(names.transliterate("Щука ёж"), "shchuka ezh")

    def test_tags_are_the_fallback_when_the_title_is_generated_or_empty(self):
        self.assertEqual(names.subject_words("Wallhaven abc123", ["night city", "ultrawide", "rain"]), ["night", "city", "rain"])
        self.assertEqual(names.subject_words("", ["Foggy forest"]), ["foggy", "forest"])
        self.assertEqual(names.subject_words("", []), ["image"])

    def test_at_most_six_words(self):
        name = names.build_name("landscape", names.subject_words("one two three four five six seven eight"), [])
        self.assertEqual(name, "landscape-one-two-three-four-five-six-001")

    def test_numbering_runs_on_within_the_prefix(self):
        existing = ["landscape-misty-lake-001", "landscape-fir-forest-007", "anime-rain-city-002", "landscape-x"]
        self.assertEqual(names.build_name("landscape", ["new", "scene"], existing), "landscape-new-scene-008")
        self.assertEqual(names.build_name("anime", ["new"], existing), "anime-new-003")
        self.assertEqual(names.build_name("night", ["new"], existing), "night-new-001")

    def test_validate_name(self):
        self.assertEqual(names.validate_name("abc-1"), "abc-1")
        for bad in ("", "Abc", "a b", "a--b", "-a", "тест"):
            with self.assertRaises(UsageError):
                names.validate_name(bad)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.root = support.temp_root()
        self.addCleanup(support.remove, self.root)
        self.tmp = Path(tempfile.mkdtemp(prefix="wall-img-"))
        self.addCleanup(support.remove, self.tmp)
        data = make_image(self.tmp / "a.png", "a")
        http = FakeHttp({"https://wallhaven.cc/api/v1/w/abc123": fixture("wallhaven_w.json"),
                         "https://w.wallhaven.cc/full/ab/wallhaven-abc123.jpg": data})
        self.fetcher = Fetcher(self.root, http, env={})
        self.fetcher.fetch_url("https://wallhaven.cc/w/abc123", genre="landscape")
        self.entry = store.list_entries(self.root)[0]

    def test_library_file_is_a_hard_link_to_the_object(self):
        result = library.rebuild(self.root)
        link = library.library_dir(self.root) / "landscape" / f"{self.entry['name']}.png"
        self.assertTrue(link.is_file())
        original = store.entry_files(self.root, self.entry)["original"]
        self.assertEqual(os.stat(link).st_ino, os.stat(original).st_ino)
        self.assertGreaterEqual(os.stat(original).st_nlink, 2)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(self.entry["name"], "landscape-mountains-fog-001")

    def test_rebuild_removes_stale_files_but_not_objects(self):
        library.rebuild(self.root)
        stale = library.library_dir(self.root) / "old" / "gone-thing-001.jpg"
        stale.parent.mkdir()
        stale.write_bytes(b"x")
        result = library.rebuild(self.root)
        self.assertFalse(stale.exists())
        self.assertFalse(stale.parent.exists())
        self.assertEqual(result["removed"], 1)
        self.assertTrue(store.has_object(self.root, self.entry["sha256"]))

    def test_entry_removed_leaves_no_library_file(self):
        library.rebuild(self.root)
        store.remove_dir(store.inbox_dir(self.root))
        library.rebuild(self.root)
        self.assertEqual(library.listing(self.root), [])
        self.assertTrue(store.has_object(self.root, self.entry["sha256"]))

    def test_copy_fallback_warns(self):
        with mock.patch.object(os, "link", side_effect=OSError("cross-device")):
            result = library.rebuild(self.root)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertEqual(len(library.listing(self.root)), 1)

    def test_rename_moves_entry_index_and_library(self):
        library.rebuild(self.root)
        result = sets.rename(self.root, self.entry["name"], "my-favourite-fog")
        self.assertEqual(result["new"], "wallhaven/my-favourite-fog")
        entry = store.find_entry(self.root, "my-favourite-fog")
        self.assertTrue(entry["renamed"])
        self.assertEqual(entry["slug"], "wallhaven-abc123")
        self.assertFalse((store.inbox_dir(self.root) / "wallhaven" / self.entry["name"]).exists())
        self.assertEqual(library.listing(self.root), ["landscape/my-favourite-fog.png"])
        again = Fetcher(self.root, self.fetcher.http, env={}).fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(again["status"], "skipped")
        self.assertEqual(len(store.list_entries(self.root)), 1)
        with self.assertRaises(UsageError):
            sets.rename(self.root, "my-favourite-fog", "my-favourite-fog")
        with self.assertRaises(UsageError):
            sets.rename(self.root, "my-favourite-fog", "Bad Name")

    def test_gc_prunes_the_library_and_keeps_referenced_objects(self):
        library.rebuild(self.root)
        sets.gc(self.root, dry_run=False)
        self.assertEqual(len(library.listing(self.root)), 1)
        self.assertTrue(store.has_object(self.root, self.entry["sha256"]))


if __name__ == "__main__":
    unittest.main()
