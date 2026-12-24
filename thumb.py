"""Session-only calibration of tap positions relative to printed key centers."""


def _step(current, mean):
    # Require more evidence to leave neutral than to return to it.
    if not current and abs(mean) < 2:
        return 0
    if abs(mean) < 1:
        mean = 0
    if abs(mean - current) < 0.9:
        return current
    return max(-5, min(5, current + (1 if mean > current else -1)))


class Calibration:
    """Track only an aggregate offset, independently on each screen axis."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._count = 0
        self._mean = (0.0, 0.0)
        self._offset = (0, 0)

    @property
    def offset(self):
        """Pixel shift for touch boundaries. Positive values are right and down."""
        return self._offset

    def observe(self, dx, dy):
        """Accept a reliable tap measured from the unshifted letter center."""
        # Letter cells are at least 44 by 40. Exclude ambiguous edge taps.
        if not (-18 <= dx <= 18 and -16 <= dy <= 16):
            return
        # Limit the influence of a single tap on the exponential moving mean.
        self._mean = tuple(mean + max(-7, min(7, delta - mean)) / 12
                           for mean, delta in zip(self._mean, (dx, dy)))
        self._count += 1
        # After warming up, move by at most one pixel per two accepted taps.
        if self._count >= 8 and self._count % 2 == 0:
            self._offset = tuple(map(_step, self._offset, self._mean))
