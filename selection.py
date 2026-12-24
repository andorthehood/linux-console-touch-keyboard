"""Use the same adaptive key boundaries for touch-down and the live map."""
from bisect import bisect_right
import re
import time

import language
import layout
import modes
import thumb

LETTERS = {code: pair[0] for code, pair in layout.CHARS.items() if pair[0].isalpha()}
STEP = 12            # A short horizontal nudge can reach the adjacent letter.
RETURN = 7           # Allow a little drift after selecting that neighbor.
IDLE = 10

_sides = {}
for row in layout.ROWS:
    for (left, _), (right, _) in zip(row, row[1:]):
        if left in LETTERS and right in LETTERS:
            _sides[left, 1] = right
            _sides[right, -1] = left


class Areas:
    """Divide the keyboard into columns wherever a row has a vertical edge."""

    def __init__(self, weights=None, offset=(0, 0), mode=None):
        self.adaptive = weights is not None
        self.mode = mode
        self.offset = offset
        self.chance = {key: (weights or {}).get(letter, 0) for key, letter in LETTERS.items()}
        # Each row has its own horizontal boundaries. Preserve the centers of
        # all keys, including the narrower ones and intentional Ctrl taps.
        rows = []
        cuts = {0, layout.WIDTH}
        for row in layout.ROWS:
            x, ends = 0, []
            for (key, width), (right, _) in zip(row, row[1:]):
                x += width
                ends.append(x + self._shift(key, right, True))
            cuts.update(ends)
            rows.append((ends, [key for key, _ in row]))
        self.cuts = sorted(cuts)
        self.columns = []
        for x in self.cuts[:-1]:
            keys = [codes[bisect_right(ends, x)] for ends, codes in rows]
            bottoms = [layout.PAD + i * layout.PITCH + self._shift(a, b, False)
                       for i, (a, b) in enumerate(zip(keys, keys[1:]), 1)]
            self.columns.append((bottoms, keys))

    def _shift(self, first, second, horizontal):
        if not self.adaptive:
            return 0
        a, b = self.chance.get(first), self.chance.get(second)
        bias = self.offset[0 if horizontal else 1]
        if a is not None and b is not None:
            # Small or similar probabilities barely move the shared edge.
            shift = round((12 if horizontal else 9) * (a - b) / (a + b + 0.05))
            limit = 14 if horizontal else 10
            return max(-limit, min(limit, shift + bias))
        if a is None and b is None:
            return 0
        other, p, sign = (first, b, -1) if a is None else (second, a, 1)
        if horizontal and other == 29:  # Ctrl is unusually wide next to A.
            return max(-20, min(-10, -13 - round(7 * min(1, p / 0.16)) + bias))
        if horizontal and other in (15, 42):  # Tab, Shift
            return sign * 9
        # Leave space, symbols and digits easy to hit when typing commands.
        return sign * round((4 if other == 57 else 7) * min(1, p / 0.18))

    def hit(self, x, y):
        y -= layout.TOP
        if 0 <= x < layout.WIDTH and 0 <= y < layout.HEIGHT:
            ends, keys = self.columns[bisect_right(self.cuts, x) - 1]
            return keys[bisect_right(ends, y)]
        return None


PLAIN = Areas()


class Selection:
    """Keep a short volatile context, cleared on navigation, inactivity or hiding."""
    def __init__(self, allowed, shifted=lambda: False):
        self.allowed = allowed
        self.shifted = shifted
        self.calibration = thumb.Calibration()
        self.enabled = True
        self.expires = 0
        self.clear()

    @property
    def context(self):
        return re.search('[a-z]*$', self._line)[0][-3:]

    def clear(self):
        self._line = ''
        self.areas = PLAIN

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.clear()
        self.calibration.reset()

    def observe(self, key, x, y):
        if (self.enabled and key in LETTERS and self.allowed()
                and layout.hit(x, y) == key):
            cx, top = layout._key_position(key)
            cy = layout.TOP + top + layout.PITCH // 2
            self.calibration.observe(x - cx, y - cy)

    def expire(self, now):
        if self._line and (now >= self.expires or not self.allowed()):
            self.clear()

    def record(self, code):
        # Called on a committed key, before one-shot modifiers are cleared.
        now = time.monotonic()
        if now >= self.expires:
            self.clear()
        if not self.enabled or code is None or not self.allowed():
            self.clear()
            return
        if code in layout.CHARS:
            char = layout.CHARS[code][self.shifted()].lower()
            self._line = (self._line + char)[-language.WINDOW:]
        elif code == 14:
            self._line = self._line[:-1]
        elif code == 57:
            self._line = (self._line + ' ')[-language.WINDOW:] if self._line else ''
        else:
            self.clear()
            return
        mode = modes.detect(self._line)
        weights = language.suggest(self._line, mode)
        self.areas = Areas(weights, self.calibration.offset, mode) if weights else PLAIN
        self.expires = now + IDLE

    def begin(self, x, y):
        self.expire(time.monotonic())
        return self.areas.hit(x, y)

    def move(self, x, y, origin, initial, previous):
        # Small drift, especially towards the suggested letter, should not
        # snap a corrected touch back to an adjacent modifier.
        if previous == initial and self.areas.hit(x, y) == initial:
            dx, dy = x - origin[0], y - origin[1]
            if max(abs(dx), abs(dy)) < 6:
                return initial
            if layout.hit(*origin) != initial:
                cx, top = layout._key_position(initial)
                cy = layout.TOP + top + layout.PITCH // 2
                if (x - cx)**2 + (y - cy)**2 < (origin[0] - cx)**2 + (origin[1] - cy)**2:
                    return initial
        return drag(x, y, origin, initial, previous)


def drag(x, y, origin, initial, previous):
    """A deliberate slide overrides any guess. Never accelerate past a neighbor."""
    x0, y0 = origin
    dx, dy = x - x0, y - y0
    key = layout.hit(x, y)
    if initial != layout.hit(x0, y0):
        return key
    if key == initial and abs(dx) > abs(dy):
        neighbor = _sides.get((key, 1 if dx > 0 else -1))
        if neighbor is not None and abs(dx) >= (RETURN if previous == neighbor else STEP):
            return neighbor
    return key
