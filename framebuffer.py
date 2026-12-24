"""Fit the logical keyboard to a packed Linux framebuffer viewport."""
import fcntl
from math import gcd
from operator import itemgetter
import struct
import sys

import layout


_W, _H = layout.WIDTH, layout.HEIGHT
_BGRX = (16, 8, 0, 8, 8, 0, 0, 8, 0)
_RGB565 = (11, 5, 0, 5, 6, 0, 0, 5, 0)
_FBIOGET_VSCREENINFO, _FBIOGET_FSCREENINFO = 0x4600, 0x4602


def _sample(i, length, source):
    """Nearest neighbor with matching endpoints, also used for touch input."""
    if i == 0 or i == length - 1:
        return 0 if i == 0 else source - 1
    return (2 * i + 1) * source // (2 * length)


def _rgb565(row):
    # Treat a whole channel as one integer and mask before shifting so bits
    # never cross byte boundaries. This avoids a Python loop over pixels.
    b, g, r = (int.from_bytes(row[i::4], 'little') for i in range(3))
    ones = int.from_bytes(b'\x01' * _W, 'little')
    low = ((b & (0xf8 * ones)) >> 3) | ((g & (0x1c * ones)) << 3)
    high = (r & (0xf8 * ones)) | ((g & (0xe0 * ones)) >> 5)
    packed = bytearray(_W * 2)
    packed[::2] = low.to_bytes(_W, 'little')
    packed[1::2] = high.to_bytes(_W, 'little')
    return packed


class Display:
    def __init__(self, fd):
        try:
            var = fcntl.ioctl(fd, _FBIOGET_VSCREENINFO, bytes(160))
            fix = fcntl.ioctl(fd, _FBIOGET_FSCREENINFO, bytes(96))
        except OSError as exc:
            raise RuntimeError(f'Cannot query Linux framebuffer: {exc}') from exc
        # fb_fix_screeninfo has a native unsigned long after its 16-byte id.
        _, length, kind, _, visual, _, _, _, stride = struct.unpack_from('@16xL4I3HI', fix)
        info = struct.unpack_from('=21I', var)
        width, height, vw, vh, x, y, bpp, gray = info[:8]
        if x + width > vw or y + height > vh:
            raise RuntimeError('Framebuffer viewport exceeds virtual resolution')
        if kind != 0 or visual != 2 or gray or info[20] or sys.byteorder != 'little':
            raise RuntimeError('Expected a little-endian packed true-color framebuffer')
        if info[8:17] != {32: _BGRX, 16: _RGB565}.get(bpp) or (
                info[18] and (bpp != 32 or info[17:20] != (24, 8, 0))):
            raise RuntimeError(f'Unsupported {bpp}-bit framebuffer, expected BGRX8888 or RGB565')
        self._configure(width, height, stride, bpp, x, y, length)

    @classmethod
    def from_size(cls, width, height, stride=None, *, bpp=32, xoffset=0, yoffset=0, length=None):
        """Create a viewport from known geometry without opening any device."""
        display = cls.__new__(cls)
        if stride is None:
            stride = (width + xoffset) * (bpp // 8)
        if length is None:
            length = (height + yoffset) * stride
        display._configure(width, height, stride, bpp, xoffset, yoffset, length)
        return display

    def _configure(self, width, height, stride, bpp, x, y, length):
        size = bpp // 8
        if bpp not in (16, 32) or width < 2 or height < 4 or min(x, y) < 0:
            raise RuntimeError(f'Unsupported framebuffer geometry {width}x{height}x{bpp}')
        if stride < (x + width) * size or length < (y + height) * stride:
            raise RuntimeError('Framebuffer stride or memory is too small for the viewport')
        self.width, self.height, self.stride = width, height, stride
        self.length = (y + height) * stride
        self.strip_height = max(2, min(height // 2, round(width * _H / _W)))
        self._top = height - self.strip_height
        self._start = (y + self._top) * stride + x * size
        self._size = size
        self._lanes = []
        common = gcd(_W, width)
        p, q = width // common, _W // common
        if width != _W and p <= 32:
            # A p:q stretch repeats every p output pixels. Copy whole lanes
            # of pixels in C rather than allocating a Python int per pixel.
            self._lanes = [(slice(i, None, p), slice((2*i+1)*q//(2*p), None, q))
                           for i in range(p)]
        elif width != _W:
            self._pick = itemgetter(*(_sample(i, width, _W) for i in range(width)))
            self._pack = struct.Struct('<' + str(width) + ('I' if size == 4 else 'H')).pack

    def rows(self, full_rows):
        return max(1, full_rows * self._top // self.height)

    def point(self, x, y):
        """Map physical screen pixels to the logical 640×480 touch surface."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            return -1, -1
        logical_y = (_sample(y, self._top, layout.TOP) if y < self._top
                     else layout.TOP + _sample(y - self._top, self.strip_height, _H))
        return _sample(x, self.width, _W), logical_y

    def paint(self, pixels, image):
        if len(image) != _W * _H * 4 or len(pixels) < self.length:
            raise ValueError('Invalid keyboard image or framebuffer mapping length')
        width = self.width * self._size
        if (self.width, self.strip_height, self._size, self.stride) == (_W, _H, 4, _W * 4):
            pixels[self._start:self._start + len(image)] = image
            return
        previous = -1
        start = self._start
        kind = 'I' if self._size == 4 else 'H'
        if self._lanes:
            scaled = bytearray(width)
            dest = memoryview(scaled).cast(kind)
        for y in range(self.strip_height):
            source = _sample(y, self.strip_height, _H)
            if source != previous:
                pos = source * _W * 4
                row = image[pos:pos + _W * 4]
                if self._size == 2:
                    row = _rgb565(row)
                if self.width != _W:
                    values = memoryview(row).cast(kind)
                    if self._lanes:
                        for target, source_part in self._lanes:
                            dest[target] = values[source_part]
                        dest[0], dest[-1] = values[0], values[-1]
                        row = scaled
                    else:
                        row = self._pack(*self._pick(values))
                previous = source
            pixels[start:start + width] = row
            start += self.stride
