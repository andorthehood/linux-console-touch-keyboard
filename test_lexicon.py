"""Tests for the optional, read-only frequency index."""
import io
import os
from pathlib import Path
import string
import sys
import unittest
from unittest.mock import patch
import zlib

sys.path.append(str(Path(__file__).resolve().parent))
import lexicon


@unittest.skipUnless(os.path.lexists(Path(lexicon.__file__).with_name('words.dat')),
                     'build words.dat to test the frequency index')
class LexiconIndexTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(lexicon._INDEX, 'words.dat exists but failed to load')

    def test_normalized_and_case_insensitive(self):
        for text in ('', 'a', 'wor', 'the ', 'THank  ', 'new y', 'computer'):
            with self.subTest(text=text):
                result = lexicon.suggest(text)
                self.assertAlmostEqual(sum(result.values()), 1)
                self.assertTrue(all(c in string.ascii_lowercase and v > 0
                                    for c, v in result.items()))
                self.assertEqual(result, lexicon.suggest(text.upper()))

    def test_preceding_word(self):
        self.assertGreater(lexicon.suggest('thank ')['y'], 0.6)
        self.assertLess(lexicon.suggest('the ')['y'], 0.1)
        self.assertGreater(lexicon.suggest('we are going t')['o'], 0.6)
        self.assertGreater(lexicon.suggest('hello worl')['d'], 0.9)
        self.assertEqual(lexicon.suggest('qzzxw t'), lexicon.suggest('t'))

    def test_prefix_weights_match_full_scan(self):
        # Verify the optimized prefix sums against direct addition.
        words, counts, *_ = lexicon._INDEX
        prefix = b'te'
        totals = {}
        for i, word in enumerate(words):
            if word.startswith(prefix) and len(word) > len(prefix):
                letter = chr(word[len(prefix)])
                totals[letter] = totals.get(letter, 0) + counts[i+1] - counts[i]
        result = lexicon.suggest('te')
        self.assertEqual(result.keys(), totals.keys())
        for c, value in totals.items():
            self.assertAlmostEqual(result[c], value / sum(totals.values()))


class LexiconTest(unittest.TestCase):
    def test_unknown_and_missing(self):
        self.assertEqual(lexicon.suggest('qzxzxzzz'), {})
        self.assertEqual(lexicon.suggest('just typed!'), {})
        with patch.object(lexicon, '_INDEX', None):
            self.assertEqual(lexicon.suggest('hello w'), {})
        with patch.object(Path, 'open', side_effect=FileNotFoundError):
            self.assertIsNone(lexicon._load(Path('missing')))

    def test_invalid_data(self):
        header = b'RGLEX01\n'
        for data in (b'', header + b'broken', header + zlib.compress(b'bad'),
                     header + zlib.compress(b'x' * 100)[:-5]):
            with patch.object(Path, 'open', return_value=io.BytesIO(data)):
                self.assertIsNone(lexicon._load(Path('broken')))


if __name__ == '__main__':
    unittest.main()
