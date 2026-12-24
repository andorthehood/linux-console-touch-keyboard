"""A box-drawn keyboard using glyphs from the Linux virtual console."""
from bisect import bisect_right
import ctypes
import fcntl
import struct
from functools import lru_cache

import layout

# Each palette gives a rule, a key legend, a modifier and a shifted hint.
PALETTES = {
    'cyan':  ('546778', 'eef3f6', '56e6ec', '98abb8'),
    'mono':  ('676767', 'f2f2f2', 'f2f2f2', 'aaaaaa'),
    'amber': ('895318', 'ffbd55', 'ffe3a3', 'ce8c32'),
    'green': ('2c7449', '69f89b', 'bcffcd', '56b975'),
}
# The standard console font uses the CP437 arrow positions.
SPECIAL = {1: 'Esc', 14: 'Bksp', 15: 'Tab', 28: 'Enter', 29: 'Ctrl',
           42: 'Shift', 56: 'Alt', 57: 'Space', 103: chr(24), 105: chr(27),
           106: chr(26), 108: chr(25), 111: 'Del'}
BLACK = bytes(4)
MODE_LABELS = {'english': 'TEXT', 'shell': 'CMD', 'code': 'CODE', 'path': 'PATH'}


def console_font(fd):
    """KDFONTOP / KD_FONT_OP_GET reads the font, never the terminal contents."""
    data = ctypes.create_string_buffer(512 * 32 * 4)
    request = struct.pack('@5IP', 1, 0, 32, 32, 512, ctypes.addressof(data))
    reply = fcntl.ioctl(fd, 0x4b72, request)
    _, _, width, height, count, _ = struct.unpack('@5IP', reply)
    if not (1 <= width <= 32 and 1 <= height <= 32 and count >= 128):
        raise ValueError('Unexpected console font dimensions')
    stride = (width + 7) // 8
    # The kernel pads each glyph to 32 scanlines.
    return tuple(tuple(int.from_bytes(data[p:p+stride], 'big') >> (stride*8 - width)
                       for p in range(c * 32 * stride, (c * 32 + height) * stride, stride))
                 for c in range(128)), width


class Grid:
    def __init__(self, fd, palette):
        self.font, self.width = console_font(fd)
        # Bound cached key tiles to the lifetime of this panel.
        self.tile = lru_cache(maxsize=240)(self._tile)
        self.set_palette(palette)

    def set_palette(self, palette):
        self.rule, self.text, self.accent, self.hint = (
            bytes.fromhex(rgb)[::-1] + b'\x00' for rgb in PALETTES[palette])
        self.tile.cache_clear()

    def stamp(self, lines, label, middle, size, ink, bg, *, preview=False):
        # Preserve the console's native scanlines on keys. Only previews grow.
        x = middle - len(label) * size // 2
        for char in label:
            rows = self.font[ord(char)]
            height = min(16, len(rows))
            if preview:
                height = min(size * 2, len(lines) - 6)
                if len(label) == 1 and char.isalnum() and any(rows):
                    # Center the visible letter, including any descender.
                    used = [i for i, mask in enumerate(rows) if mask]
                    rows = rows[used[0]:used[-1] + 1]
                    height = min(len(lines) - 10, len(rows) * size // self.width)
            y = (len(lines) - height) // 2
            for j in range(height):
                mask = rows[j * len(rows) // height]
                stripe = b''.join(ink if mask & (1 << (self.width - 1 - i*self.width//size))
                                  else bg for i in range(size))
                lines[y + j][4*x:4*(x+size)] = stripe
            x += size

    def _preview_label(self, lines, code, label):
        label = SPECIAL.get(code, label)
        size = min(32, len(lines) - 12) if len(label) == 1 else 16
        center = len(lines[0]) // (2 * 4)
        self.stamp(lines, label, center, size, BLACK, self.accent, preview=True)

    def _tile(self, code, width, shift, down, first, last, background=BLACK, mapped=False, status=''):
        bg = self.accent if down else background
        lines = [bytearray(bg * width) for _ in range(layout.PITCH)]
        if code in layout.CHARS:
            legend = layout.CHARS[code][shift]
            paired = not legend.isalpha()
            size = min(8, self.width, (width - 16) // 2) if paired else min(8, self.width)
            offset = (size + 8) // 2 if paired else 0
            self.stamp(lines, legend, width//2 - offset, size, BLACK if down else self.text, bg)
            if paired:
                self.stamp(lines, layout.CHARS[code][not shift], width//2 + offset,
                           size, BLACK if down else self.hint, bg)
        else:
            label = SPECIAL[code]
            size = min(8, self.width, (width - 8) // len(label))
            self.stamp(lines, label, width//2, size, BLACK if down else self.accent, bg)
            if code == 57:
                hint = BLACK if down else self.hint
                self.stamp(lines, '< MAP' if mapped else '< GRID', 42, 8, hint, bg)
                self.stamp(lines, (status or 'ON') + ' >', width - 42, 8, hint, bg)
        for line in lines:
            line[:8 if first else 4] = self.rule * (2 if first else 1)
            line[-8 if last else -4:] = self.rule * (2 if last else 1)
        lines[0] = lines[-1] = self.rule * width
        return tuple(map(bytes, lines))

    def _map(self, areas, active, preview, smart):
        """Paint one band per change in the actual touch-down boundaries."""
        fills = {}
        for row in layout.ROWS:
            for key, _ in row:
                # Discrete shades keep the cache of rendered legends small.
                level = min(5, round(areas.chance.get(key, 0) * 16))
                fills[key] = (self.accent if key in active or key == preview else
                              bytes(v * (level + 1) // 19 for v in self.text))

        breaks = {0, layout.HEIGHT}
        for ends, _ in areas.columns:
            breaks.update(ends)
        cuts = sorted(breaks)
        parts = []
        for y, stop in zip(cuts, cuts[1:]):
            top, body = [], []
            previous = None
            for i, (ends, keys) in enumerate(areas.columns):
                key = keys[bisect_right(ends, y)]
                width = areas.cuts[i + 1] - areas.cuts[i]
                line = fills[key] * width
                if key != previous:
                    line = self.rule + line[4:]
                body.append(line)
                top.append(self.rule * width if not y or y in ends else line)
                previous = key
            parts.extend((b''.join(top), b''.join(body) * (stop - y - 1)))
        image = bytearray().join(parts)
        stride = layout.WIDTH * 4
        image[-stride:] = self.rule * layout.WIDTH
        for offset in range(stride - 4, len(image), stride):
            image[offset:offset+4] = self.rule

        # Keep the legends stationary, even while the target around one grows.
        status = MODE_LABELS.get(areas.mode, 'ON') if smart else 'OFF'
        for i, row in enumerate(layout.ROWS):
            x = 0
            y = layout.PAD + i * layout.PITCH
            for key, width in row:
                down = key in active or key == preview
                tile = self.tile(key, width, 42 in active, down, False, False, fills[key], True,
                                 status if key == 57 else '')
                if key in layout.CHARS:
                    half = 6 if layout.CHARS[key][0].isalpha() else 13
                else:
                    half = width // 2 - 3 if key == 57 else 4 * len(SPECIAL[key]) + 1
                a, b = (width // 2 - half)*4, (width // 2 + half)*4
                for j in range(12, 28):
                    start = (y + j) * stride + x * 4
                    image[start+a:start+b] = tile[j][a:b]
                x += width
        return image

    def render(self, active=frozenset(), preview=None, areas=None, smart=True):
        if areas is not None:
            image = self._map(areas, active, preview, smart)
            return layout.render_panel([image], preview, 42 in active, self.accent, BLACK,
                                       self._preview_label)
        pad = BLACK * (layout.PAD * layout.WIDTH)
        parts = [pad]
        for row in layout.ROWS:
            tiles = [self.tile(code, width, 42 in active, code in active or code == preview,
                               i == 0, i == len(row)-1, status='' if smart else 'OFF')
                     for i, (code, width) in enumerate(row)]
            for line in zip(*tiles):
                parts.extend(line)
        parts.append(pad)
        return layout.render_panel(parts, preview, 42 in active, self.accent, BLACK,
                                   self._preview_label)
