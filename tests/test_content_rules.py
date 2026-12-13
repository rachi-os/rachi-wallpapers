import unittest

from tools.wall import contentfilter


class ContentRuleTests(unittest.TestCase):
    def test_a_whole_tag_matches_and_a_longer_tag_does_not(self):
        exact = contentfilter.DEFAULT_EXCLUDE_EXACT_TAGS
        self.assertEqual(contentfilter.excluded_exact_tag(["nature", "Logo"], exact), "Logo")
        self.assertIsNone(contentfilter.excluded_exact_tag(["texture", "context menu"], exact))

    def test_a_name_word_matches_only_as_a_whole_word(self):
        words = contentfilter.DEFAULT_EXCLUDE_NAME_WORDS
        self.assertEqual(contentfilter.excluded_name_word("more-plyazh-leto-040", words), "plyazh")
        self.assertIsNone(contentfilter.excluded_name_word("gory-peskovik-tuman", words))


if __name__ == "__main__":
    unittest.main()
