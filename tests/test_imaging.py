import tempfile
import unittest
from pathlib import Path

import support
from wall import imaging


class ImagingTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="wall-img-"))
        self.addCleanup(support.remove, self.dir)

    def test_average_hash_separates_different_images(self):
        first, second, same = (self.dir / name for name in ("a.png", "b.png", "a2.png"))
        support.make_image(first, "a")
        support.make_image(second, "b")
        support.make_image(same, "a", comment="other bytes")
        self.assertLessEqual(imaging.hamming(imaging.average_hash(str(first)), imaging.average_hash(str(same))), 5)
        self.assertGreater(imaging.hamming(imaging.average_hash(str(first)), imaging.average_hash(str(second))), 5)

    def test_sniff_rejects_non_images(self):
        path = self.dir / "x.bin"
        path.write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")
        with self.assertRaises(Exception):
            imaging.sniff(str(path))


if __name__ == "__main__":
    unittest.main()
