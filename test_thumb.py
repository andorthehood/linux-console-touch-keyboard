"""Synthetic tap offsets, independent of the display and input devices."""
from pathlib import Path
import sys
import unittest

sys.path.append(str(Path(__file__).resolve().parent))
from thumb import Calibration


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.model = Calibration()

    def repeat(self, dx, dy, n):
        for _ in range(n):
            self.model.observe(dx, dy)

    def test_learns_both_axes_without_jump(self):
        self.repeat(-6, 4, 7)
        self.assertEqual(self.model.offset, (0, 0))
        for _ in range(6):
            before = self.model.offset
            self.repeat(-6, 4, 2)
            for old, new in zip(before, self.model.offset):
                self.assertIsInstance(new, int)
                self.assertLessEqual(abs(old - new), 1)
        x, y = self.model.offset
        self.assertLessEqual(x, -4)
        self.assertGreaterEqual(y, 2)

    def test_centered_jitter_and_an_isolated_bad_tap(self):
        for _ in range(30):
            for sample in ((1, 2), (-2, -1), (2, -2), (-1, 1)):
                self.model.observe(*sample)
                self.assertEqual(self.model.offset, (0, 0))
        self.model.observe(16, -16)
        self.repeat(0, 0, 20)
        self.assertEqual(self.model.offset, (0, 0))

    def test_rejects_edges_and_outliers(self):
        self.repeat(20, -8, 100)
        self.repeat(-9, 18, 100)
        self.repeat(100, 100, 100)
        self.assertEqual(self.model.offset, (0, 0))

    def test_bounds_and_recovery(self):
        self.repeat(10, -10, 100)
        self.assertEqual(self.model.offset, (5, -5))
        self.repeat(-10, 10, 100)
        self.assertEqual(self.model.offset, (-5, 5))
        self.repeat(0, 0, 60)
        self.assertEqual(self.model.offset, (0, 0))

    def test_reset_forgets_warmup_and_bias(self):
        self.repeat(8, 5, 20)
        self.model.reset()
        self.assertEqual(self.model.offset, (0, 0))
        self.repeat(8, 5, 7)
        self.assertEqual(self.model.offset, (0, 0))


if __name__ == '__main__':
    unittest.main()
