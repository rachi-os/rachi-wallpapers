import json
import unittest

import support
from test_publish import FakeGh
from wall import cli, net, publish, verify
from wall.errors import NetworkError, NotFoundError, UsageError

SHA_A = "a" * 64
SHA_B = "b" * 64


def entry(sha, licence="CC0-1.0", author="Someone", extra=""):
    return f'[[image]]\nid = "x-{sha[:2]}"\nlicence = "{licence}"\nauthor = "{author}"\nsource = "https://example.org/{sha[:2]}"\nsha256 = "{sha}"\n{extra}\n'


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.root = support.temp_root()
        self.addCleanup(support.remove, self.root)

    def write(self, *blocks):
        (self.root / "sources.toml").write_text("\n".join(blocks), encoding="utf-8")

    def publisher(self, releases):
        return publish.Publisher(FakeGh(releases), net.Throttle(sleep=lambda seconds: None, clock=lambda: 0.0))

    def test_empty_sources_pass_every_check(self):
        report = verify.run(self.root, True, True, 5, 1, self.publisher({}), lambda source: "")
        self.assertTrue(report["ok"])
        self.assertEqual(verify.exit_code(report), 0)

    def test_licences_allowed(self):
        self.write(
            entry(SHA_A),
            entry(SHA_B, "CC-BY-4.0"),
            entry("c" * 64, "PDM-1.0", ""),
            entry("d" * 64, "permission", "Ann", 'permission_date = "2026-12-01"'),
        )
        self.assertEqual(verify.check_licences(self.root)["forbidden"], [])

    def test_licences_forbidden(self):
        self.write(
            entry(SHA_A, "CC-BY-4.0", ""),
            entry(SHA_B, "Pexels-License"),
            entry("c" * 64, "permission", "Ann"),
            entry("d" * 64, "CC-BY-NC-4.0"),
            entry("e" * 64, "CC-BY-NC-4.0", extra='withdrawn = { reason = "x", date = "2026-12-01" }'),
        )
        report = verify.run(self.root, licences=True)
        self.assertEqual(len(report["licences"]["forbidden"]), 4)
        self.assertEqual(verify.exit_code(report), 1)

    def test_releases_match_missing_and_mismatch(self):
        self.write(entry(SHA_A), entry(SHA_B), entry("c" * 64))
        releases = {
            "objects-a": {f"{SHA_A}.jpg": f"sha256:{SHA_A}", f"{SHA_A}.screen.webp": "sha256:whatever"},
            "objects-b": {f"{SHA_B}.png": "sha256:" + "0" * 64},
        }
        part = verify.check_releases(self.root, self.publisher(releases))
        self.assertEqual(part["ok"], 1)
        self.assertEqual([item["id"] for item in part["missing"]], ["x-cc"])
        self.assertEqual([item["id"] for item in part["mismatched"]], ["x-bb"])

    def test_missing_alone_is_not_an_error(self):
        self.write(entry(SHA_A))
        report = verify.run(self.root, releases=True, publisher=self.publisher({}))
        self.assertEqual(len(report["releases"]["missing"]), 1)
        self.assertEqual(verify.exit_code(report), 0)

    def test_releases_mismatch_exits_1_and_never_uploads(self):
        self.write(entry(SHA_A))
        gh = FakeGh({"objects-a": {f"{SHA_A}.jpg": None}})
        publisher = publish.Publisher(gh, net.Throttle(sleep=lambda seconds: None, clock=lambda: 0.0))
        report = verify.run(self.root, releases=True, publisher=publisher)
        self.assertEqual(verify.exit_code(report), 1)
        self.assertEqual(gh.uploaded, [])
        self.assertTrue(all(call[0] == "api" for call in gh.calls))

    def test_sample_is_seeded_and_compares(self):
        self.write(*[entry(f"{index:02x}" * 32) for index in range(10)])
        seen = []

        def hasher(source):
            seen.append(source)
            return "0" * 64

        first = verify.check_sample(self.root, 3, 7, hasher)
        again = []
        verify.check_sample(self.root, 3, 7, lambda source: again.append(source) or "0" * 64)
        self.assertEqual(seen, again)
        self.assertEqual(first["checked"], 3)
        self.assertEqual(len(first["mismatched"]), 3)

    def test_sample_match_and_unreachable(self):
        self.write(entry(SHA_A), entry(SHA_B))

        def hasher(source):
            if source.endswith("aa"):
                return SHA_A
            raise NetworkError("down")

        report = verify.run(self.root, sample=5, seed=1, hasher=hasher)
        self.assertEqual(report["sample"]["matched"], 1)
        self.assertEqual(verify.exit_code(report), 4)

    def test_usage_errors(self):
        with self.assertRaises(UsageError):
            verify.run(self.root)
        with self.assertRaises(UsageError):
            verify.run(self.root, sample=0)

    def test_download_sha256_uses_fallback_and_temp_file(self):
        from wall.parsers import Item

        class Http:
            def __init__(self):
                self.urls = []

            def download(self, url, part):
                self.urls.append(url)
                if url == "bad":
                    raise NotFoundError("gone")
                open(part, "wb").write(b"data")

        class Fetcher:
            http = Http()

            def resolve(self, url):
                return Item("s", "x", url, "bad", fallback_urls=["good"])

        import hashlib

        self.assertEqual(verify.download_sha256(Fetcher(), "https://example.org/p"), hashlib.sha256(b"data").hexdigest())
        self.assertEqual(Fetcher.http.urls, ["bad", "good"])

    def test_cli_codes(self):
        self.write(entry(SHA_A, "CC-BY-NC-4.0"))
        args = cli.build_parser().parse_args(["verify", "--licences", "--json"])
        self.assertEqual(cli.run(args, self.root), 1)
        self.assertEqual(cli.main(["verify"]), 2)
        self.assertEqual(cli.main(["verify", "--sample", "0"]), 2)


if __name__ == "__main__":
    unittest.main()
