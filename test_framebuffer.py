"""Synthetic framebuffer metadata and buffers only."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parent))
import framebuffer as fb


class DisplayTest(unittest.TestCase):
    def test_native_strip(self):
        display = fb.Display.from_size(640, 480, 2560)
        self.assertEqual(display.rows(30), 17)
        self.assertEqual(display.strip_height, 208)
        pixels = bytearray(b'x' * display.length)
        image = bytes(range(256)) * (640 * 208 * 4 // 256)
        display.paint(pixels, image)
        self.assertEqual(pixels, b'x' * (272 * 2560) + image)
        self.assertEqual(display.point(370, 416), (370, 416))

    def test_scaling_matches_touch(self):
        image = b''.join(struct.pack('<HH', x, y + 272)
                         for y in range(208) for x in range(640))
        for width, height in ((320, 240), (480, 800), (641, 480), (800, 480), (1280, 720)):
            with self.subTest(width=width, height=height):
                display = fb.Display.from_size(width, height)
                pixels = bytearray(display.length)
                display.paint(pixels, image)
                top = height - display.strip_height
                self.assertGreaterEqual(top, height // 2)
                self.assertEqual(display.point(0, top), (0, 272))
                self.assertEqual(display.point(width-1, height-1), (639, 479))
                self.assertEqual(display.point(0, top-1), (0, 271))
                self.assertEqual(display.point(-1, top), (-1, -1))
                self.assertFalse(any(pixels[:top * width * 4]))
                for y in (top, top + 1, (top + height) // 2, height - 1):
                    for x in (0, width // 3, width - 1):
                        sample = struct.unpack_from('<HH', pixels, (y * width + x) * 4)
                        self.assertEqual(display.point(x, y), sample)

    def test_rgb565(self):
        display = fb.Display.from_size(320, 240, bpp=16)
        pixels = bytearray(display.length)
        line = bytes((0, 0, 255, 0, 0, 255, 0, 0, 255, 0, 0, 0, 9, 167, 234, 0)) * 160
        display.paint(pixels, line * 208)
        for x in range(display.width):
            i = display.point(x, 239)[0] * 4
            b, g, r = line[i:i+3]
            expected = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
            self.assertEqual(struct.unpack_from('<H', pixels, 239 * 640 + x * 2)[0], expected)

    def query(self, *, depth=32, red_offset=16, virtual_width=700, visual=2):
        var, fix = bytearray(160), bytearray(96)
        struct.pack_into('=8I', var, 0, 640, 480, virtual_width, 960, 8, 480, depth, 0)
        struct.pack_into('=9I', var, 32, red_offset, 8, 0, 8, 8, 0, 0, 8, 0)
        base = 16 + struct.calcsize('@L')
        struct.pack_into('=I', fix, base, 2800 * 960)
        struct.pack_into('=I', fix, base + 12, visual)
        struct.pack_into('=I', fix, base + 24, 2800)
        with patch.object(fb.fcntl, 'ioctl', side_effect=lambda fd, req, data:
                          {0x4600: var, 0x4602: fix}[req]):
            return fb.Display(-1)

    def test_panned_padded_viewport(self):
        display = self.query()
        self.assertEqual((display.width, display.height, display.stride), (640, 480, 2800))
        pixels = bytearray(b'x' * display.length)
        display.paint(pixels, b'y' * (640 * 208 * 4))
        self.assertEqual(pixels, b'x' * (752 * 2800) +
                         (b'x' * 32 + b'y' * 2560 + b'x' * 208) * 208)

    def test_invalid_fails_before_writing(self):
        for invalid in (dict(depth=24), dict(red_offset=0), dict(virtual_width=640),
                        dict(visual=3)):
            with self.assertRaises(RuntimeError):
                self.query(**invalid)
        for invalid in (dict(stride=2100), dict(length=128), dict(bpp=8)):
            with self.assertRaises(RuntimeError):
                fb.Display.from_size(640, 480, **invalid)
        pixels = bytearray(100)
        with self.assertRaises(ValueError):
            fb.Display.from_size(640, 480).paint(pixels, bytes(640 * 208 * 4))
        self.assertEqual(pixels, bytes(100))


if __name__ == '__main__':
    unittest.main()
