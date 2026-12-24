"""Public examples and synthetic key events only."""
import math
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parent))
import language
import layout
import lexicon
import neural
import selection


class LanguageTest(unittest.TestCase):
    def test_exported_weights(self):
        raw = Path(neural.__file__).with_name('keyboard.gru').read_bytes()
        weights = struct.unpack('<19227f', raw)
        self.assertTrue(all(map(math.isfinite, weights)))
        self.assertTrue(any(weights))

    @unittest.skipUnless(os.path.lexists(Path(neural.__file__).with_name('nextchar.so')),
                         'build nextchar.so to test native inference')
    def test_native_inference_matches_independent_reference(self):
        # Check the model export and native cell equations against scalar Python.
        raw = Path(neural.__file__).with_name('keyboard.gru').read_bytes()
        it = iter(struct.unpack('<19227f', raw))
        def matrix(rows, cols):
            return [[next(it) for i in range(cols)] for j in range(rows)]
        def layer(h, w, bias):
            return [b + sum(a*v for a, v in zip(h, col))
                    for b, col in zip(bias, zip(*w))]
        def gate(z):
            return 1/(1+math.exp(-z))
        emb, hidden, out, bias = matrix(27,192), matrix(64,192), matrix(64,27), matrix(1,27)[0]
        self.assertIsNotNone(neural._MODEL)
        h = [0]*64
        for char in ' the':
            e = emb[0 if char == ' ' else ord(char)-96]
            u = layer(h, hidden, [0]*192)
            for i in range(64):
                r = gate(e[i]+u[i])
                z = gate(e[i+64]+u[i+64])
                h[i] = z*h[i] + (1-z)*math.tanh(e[i+128]+r*u[i+128])
        exp = list(map(math.exp, layer(h, out, bias)[1:]))
        actual = neural.suggest('the')
        for c, val in zip('abcdefghijklmnopqrstuvwxyz', exp):
            self.assertAlmostEqual(actual[c], val/sum(exp), places=5)
        self.assertNotEqual(neural.suggest('chan'), neural.suggest('than'))

    @unittest.skipUnless(os.path.lexists(Path(lexicon.__file__).with_name('words.dat')),
                         'build words.dat to test word-pair prediction')
    def test_word_pair_prediction(self):
        self.assertIsNotNone(lexicon._INDEX)
        weights = language.suggest('thank ')
        self.assertAlmostEqual(sum(weights.values()), 1)
        self.assertEqual(max(weights, key=weights.get), 'y')

    def test_predictions_and_fallback(self):
        cases = {'I would like to th': 'a', 'I think th': 'e', 'sudo apt ins': 't',
                 'git st': 'a', '/usr/lo': 'c', 'sys.ar': 'g'}
        for text, expected in cases.items():
            weights = language.suggest(text)
            self.assertAlmostEqual(sum(weights.values()), 1)
            self.assertEqual(max(weights, key=weights.get), expected, text)
        with patch.object(neural, '_MODEL', None), patch.object(lexicon, '_INDEX', None):
            self.assertGreater(language.suggest('th')['e'], 0.3)

    def test_context_limit_backspace_and_resets(self):
        model = selection.Selection(lambda: True)
        codes = {pair[0]: k for k, pair in layout.CHARS.items()}
        for c in 'git st':
            model.record(57 if c == ' ' else codes[c])
        self.assertEqual(model.areas.mode, 'shell')
        model.record(14)
        self.assertEqual(model._line, 'git s')
        model.record(28)
        self.assertFalse(model._line)
        for c in 'abcdefghijklmnopqrstuvwxyz' * 2:
            model.record(codes[c])
        self.assertEqual(len(model._line), language.WINDOW)
        model.expire(model.expires)
        self.assertEqual(model._line, '')
        self.assertIs(model.areas, selection.PLAIN)
        model.record(codes['/'])
        model.record(codes['u'])
        self.assertEqual(model.areas.mode, 'path')
        model.record(105)
        self.assertFalse(model._line)
        model.allowed = lambda: False
        with patch.object(language, 'suggest') as predict:
            model.record(30)
            self.assertFalse(model._line)
            predict.assert_not_called()

    def test_centers_protected_despite_extreme_bias(self):
        for dx in (-5, 5):
            for dy in (-5, 5):
                for letter in selection.LETTERS.values():
                    areas = selection.Areas({letter: 1}, (dx, dy))
                    for row in layout.ROWS:
                        for code, width in row:
                            x, y = layout._key_position(code)
                            self.assertEqual(areas.hit(x,y+292), code)

if __name__ == '__main__':
    unittest.main()
