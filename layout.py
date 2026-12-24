"""US console keyboard in logical coordinates, scaled by the framebuffer driver."""
from functools import lru_cache

WIDTH, HEIGHT = 640, 208
SCREEN_HEIGHT = 480
TOP = SCREEN_HEIGHT - HEIGHT
PAD, PITCH = 4, 40

# (Linux key code, width including gutter). Each row spans the whole panel.
ROWS = (
    [(1, 52)] + [(n, 44) for n in range(2, 14)] + [(14, 60)],
    [(15, 64)] + [(n, 48) for n in range(16, 28)],
    [(29, 76)] + [(n, 45) for n in range(30, 41)] + [(28, 69)],
    [(42, 84)] + [(n, 44) for n in range(44, 54)] + [(103, 58), (111, 58)],
    [(56, 76), (41, 52), (43, 52), (57, 286), (105, 58), (108, 58), (106, 58)],
)
CHARS = {
    **dict(zip(range(2, 14), zip("1234567890-=", "!@#$%^&*()_+"))),
    **dict(zip(range(16, 28), zip("qwertyuiop[]", "QWERTYUIOP{}"))),
    **dict(zip(range(30, 41), zip("asdfghjkl;'", 'ASDFGHJKL:"'))),
    **dict(zip(range(44, 54), zip("zxcvbnm,./", "ZXCVBNM<>?"))),
    41: "`~", 43: "\\|",
}
LABELS = {1: "ESC", 14: "⌫", 15: "TAB", 28: "ENTER", 29: "CTRL",
           42: "SHIFT", 56: "ALT", 57: "⎵", 103: "↑", 105: "←", 106: "→",
           108: "↓", 111: "DEL"}
_PREVIEW_LABELS = {**LABELS, 14: 'BKSP', 57: 'SPACE'}


def hit(x, y):
    """Translate a screen position to a key. Gutters belong to the closest key."""
    if 0 <= x < WIDTH and TOP <= y < SCREEN_HEIGHT:
        row = min(4, max(0, (int(y) - TOP - PAD) // PITCH))
        for code, width in ROWS[row]:
            if x < width:
                return code
            x -= width
    return None


def _key_position(key):
    """Return the horizontal center and the top of a key in panel pixels."""
    for row, keys in enumerate(ROWS):
        x = 0
        for code, width in keys:
            if code == key:
                return x + width // 2, PAD + row * PITCH
            x += width
    raise ValueError(f'Unknown key {key}')


# Five-bit rows, top to bottom. Descenders use an eighth row.
_FONT = {
    '0': '0e11131519110e', '1': '040c040404040e', '2': '0e11010204081f',
    '3': '1e01010e01011e', '4': '02060a121f0202', '5': '1f10101e01011e',
    '6': '0608101e11110e', '7': '1f010204080808', '8': '0e11110e11110e',
    '9': '0e11110f01020c', 'a': '00000e010f110f', 'b': '10101e1111111e',
    'c': '00000f1010100f', 'd': '01010f1111110f', 'e': '00000e111f100e',
    'f': '0304041e040404', 'g': '00000f11110f010e', 'h': '10101e11111111',
    'i': '04000c0404040e', 'j': '020006020202120c', 'k': '10101214181412',
    'l': '0c040404040403', 'm': '00001a15151515', 'n': '00001e11111111',
    'o': '00000e1111110e', 'p': '00001e11111e1010', 'q': '00000f11110f0101',
    'r': '00001619101010', 's': '00000f100e011e', 't': '00081e08080906',
    'u': '0000111111110f', 'v': '00001111110a04', 'w': '0000111115150a',
    'x': '0000110a040a11', 'y': '00001111110f010e', 'z': '00001f0204081f',
    'A': '0e11111f111111', 'B': '1e11111e11111e', 'C': '0f10101010100f',
    'D': '1e11111111111e', 'E': '1f10101e10101f', 'F': '1f10101e101010',
    'G': '0f10101711110f', 'H': '1111111f111111', 'I': '0e04040404040e',
    'J': '0702020202120c', 'K': '11121418141211', 'L': '1010101010101f',
    'M': '111b1515111111', 'N': '11191915131311', 'O': '0e11111111110e',
    'P': '1e11111e101010', 'Q': '0e11111115120d', 'R': '1e11111e141211',
    'S': '0f10100e01011e', 'T': '1f040404040404', 'U': '1111111111110e',
    'V': '11111111110a04', 'W': '1111111515150a', 'X': '11110a040a1111',
    'Y': '11110a04040404', 'Z': '1f01020408101f', '!': '04040404040004',
    '@': '0e11171716100f', '#': '0a0a1f0a1f0a0a', '$': '040f140e051e04',
    '%': '19190204081313', '^': '040a1100000000', '&': '0c12140815120d',
    '*': '0004150e150400', '(': '02040808080402', ')': '08040202020408',
    '-': '0000001f000000', '_': '0000000000001f', '=': '00001f001f0000',
    '+': '0004041f040400', '[': '0e08080808080e', ']': '0e02020202020e',
    '{': '06080810080806', '}': '0c02020102020c', ';': '00040000040408',
    ':': '00040000000400', "'": '04040800000000', '"': '0a0a0a00000000',
    ',': '00000000040408', '.': '00000000000c0c', '/': '01010204081010',
    '<': '00020408040200', '>': '00080402040800', '?': '0e110102040004',
    '`': '08040000000000', '~': '00000916000000', '\\': '10100804020101',
    '|': '04040404040404', '↑': '00040e15040400', '↓': '000404150e0400',
    '←': '0004081f080400', '→': '0004021f020400', '⎵': '00000000111f00',
}

# Little-endian framebuffer pixels. The background separates the keycaps.
_BG, _FACE, _SIDE, _TEXT, _MINT, _HINT, _DOWN = (
    bytes.fromhex(rgb)[::-1] + b'\x00' for rgb in
    ('0c1421', '29394f', '182b41', 'f5f8ff', '71edca', 'a3c4dd', 'ffc865')
)


def _stamp(lines, text, cx, cy, scale, ink, face):
    x = cx - (len(text) * 6 - 1) * scale // 2
    for char in text:
        for i, mask in enumerate(bytes.fromhex(_FONT[char])):
            stripe = b''.join((ink if mask & (16 >> j) else face) * scale
                              for j in range(5))
            y = cy - 7 * scale // 2 + i * scale
            for line in lines[y:y + scale]:
                line[x * 4:x * 4 + len(stripe)] = stripe
        x += 6 * scale


def render_panel(parts, preview, shift, face, ink, draw_label=None):
    """Overlay a magnified key on the keyboard strip, leaving the VT untouched."""
    if preview is None:
        return b''.join(parts)
    image = bytearray().join(parts)
    label = CHARS[preview][shift] if preview in CHARS else _PREVIEW_LABELS[preview]
    cx, top = _key_position(preview)
    below = top == PAD
    # The second row only has one row of space above it.
    compact = top == PAD + PITCH
    height, tail = (36, 8) if compact else (52, 14)
    width = max(60, len(label) * 18 + 16)
    left = max(0, min(WIDTH - width, cx - width // 2))
    y = top + PITCH + tail if below else top - tail - height

    # Stepped corners and a dark outline separate the preview from nearby keys.
    lines = []
    corners = (8, 5, 3, 2, 2, 1, 1, 1, 0)
    for row in range(height):
        d = min(row, height - 1 - row)
        inset = corners[min(d - 2, 8)] + 2 if d >= 2 else width // 2
        line = bytearray(ink * width)
        line[inset * 4:(width - inset) * 4] = face * (width - 2 * inset)
        lines.append(line)
    if draw_label:
        draw_label(lines, preview, label)
    else:
        scale = (4 if compact else 5) if len(label) == 1 else 3
        cy = height // 2 - (scale // 2 if label in 'gjpqy' else 0)
        _stamp(lines, label, width // 2, cy, scale, ink, face)
    for row, line in enumerate(lines):
        edge = corners[min(row, height - 1 - row, 8)]
        offset = ((y + row) * WIDTH + left) * 4
        image[offset + edge*4:offset + (width-edge)*4] = line[edge*4:(width-edge)*4]

    # Point at the actual key, even when the bubble has to shift at an edge.
    for i in range(tail + 2):
        row = top + PITCH + i if below else top - 1 - i
        radius = i + 1
        inner = max(0, radius - 3)
        offset = (row * WIDTH + cx) * 4
        image[offset - radius*4:offset + radius*4] = ink * (radius * 2)
        image[offset - inner*4:offset + inner*4] = face * (inner * 2)
    return image


@lru_cache(maxsize=240)
def _tile(code, width, shift, down):
    face, ink = (_FACE, _TEXT) if code in CHARS else (_SIDE, _MINT)
    if down or code == 28:
        face, ink = (_DOWN if down else _MINT), _BG
    lines = []
    for y in range(PITCH):
        inset = (width, 5, 3, 2)[min(y, PITCH - 1 - y, 3)]
        line = bytearray(_BG * width)
        if inset < width:
            line[inset * 4:-inset * 4] = face * (width - 2 * inset)
        lines.append(line)

    if code in CHARS:
        label = CHARS[code][shift]
        if label.isalpha():
            _stamp(lines, label, width // 2, 20 if shift else 19, 2, ink, face)
        else:
            _stamp(lines, label, width // 2 - 9, 20, 2, ink, face)
            _stamp(lines, CHARS[code][not shift], width // 2 + 9, 20, 2,
                   ink if down else _HINT, face)
    elif code == 14:
        # Backspace is a left-facing tag with a cross.
        for i in range(-10, 11):
            a, b = 11 + abs(i), 46
            lines[20 + i][a * 4:b * 4] = ink * (b - a)
            if abs(i) <= 5:
                for x in (32 - i, 32 + i):
                    lines[20 + i][(x - 1) * 4:(x + 2) * 4] = face * 3
    else:
        text = LABELS[code]
        _stamp(lines, text, width // 2, 20, 2, ink, face)
    return tuple(map(bytes, lines))


def render(active=frozenset(), preview=None):
    """Render the keyboard strip as BGRX bytes. Shift and pressed keys light up."""
    pad = _BG * (WIDTH * PAD)
    parts = [pad]
    for row in ROWS:
        keys = [_tile(code, width, 42 in active, code in active or code == preview)
                for code, width in row]
        for scanline in zip(*keys):
            parts.extend(scanline)
    parts.append(pad)
    return render_panel(parts, preview, 42 in active, _DOWN, _BG)
