"""Resolve Linux input nodes and map evdev touch frames onto a logical panel."""
import fcntl
import os
from pathlib import Path
import re
import struct

from controls import BTN_TOUCH, EV_ABS, EV_KEY, EV_SYN, SYN_REPORT, SYN_DROPPED

_SYS = Path('/sys/class/input')
_DEV = Path('/dev/input')
_EVENT = re.compile(r'event[0-9]+')
_MT_SLOT, _MT_X, _MT_Y, _TRACKING_ID = 47, 53, 54, 57


def _bits(path):
    # sysfs prints hexadecimal unsigned longs, most significant word first.
    value = 0
    for word in path.read_text().split():
        value = (value << (8 * struct.calcsize('L'))) | int(word, 16)
    return value


def _direct_touch(node):
    if not _bits(node / 'properties') & 2:  # INPUT_PROP_DIRECT
        return False
    axes = _bits(node / 'capabilities/abs')
    if axes & 3 == 3 and _bits(node / 'capabilities/key') & (1 << BTN_TOUCH):
        return True
    return all(axes & (1 << axis) for axis in (_MT_SLOT, _MT_X, _MT_Y, _TRACKING_ID))


def resolve(spec):
    """Match one exact device name, a direct touchscreen, or an evdev path."""
    spec = os.fspath(spec)
    path = Path(spec)
    if path.is_absolute():
        if path.parent not in (_DEV, _DEV / 'by-id', _DEV / 'by-path'):
            raise ValueError(f'Expected an input event device, got {spec!r}')
        path = path.resolve(strict=True)
        if path.parent != _DEV or not _EVENT.fullmatch(path.name):
            raise ValueError(f'Expected an input event device, got {path}')
        return path

    matches = []
    for event in _SYS.glob('event*'):
        if not _EVENT.fullmatch(event.name):
            continue
        node = event / 'device'
        try:
            match = (_direct_touch(node) if spec == 'auto'
                     else (node / 'name').read_text().rstrip('\n') == spec)
            if match:
                matches.append(_DEV / event.name)
        except FileNotFoundError:
            continue  # Unplugged while enumerating.
    if not matches:
        raise FileNotFoundError(f'No input device matches {spec!r}')
    if len(matches) > 1:
        paths = ', '.join(map(str, sorted(matches)))
        raise ValueError(f'Multiple devices match {spec!r}. Specify one of {paths}')
    return matches[0]


def selected(config):
    """Resolve the same devices for preflight checks and login permissions."""
    inputs = {'touch': resolve(config.touch)}
    if config.device and config.bindings:
        inputs['buttons'] = resolve(config.device)
        if inputs['buttons'] == inputs['touch']:
            raise ValueError('Button and touch devices must be separate')
    return inputs


def stable_path(path):
    """Prefer stable aliases when generating systemd DeviceAllow entries."""
    for folder in ('by-id', 'by-path'):
        for link in sorted((_DEV / folder).glob('*')):
            if re.fullmatch(r'[A-Za-z0-9._:+-]+', link.name) and link.resolve() == path:
                return link
    return path


def open_event(spec):
    return os.open(resolve(spec), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)


def _axis(fd, code):
    # EVIOCGABS returns value, minimum, maximum, fuzz, flat and resolution.
    return struct.unpack('6i', fcntl.ioctl(fd, 0x80184540 + code, bytes(24)))[:3]


def _scale(value, bounds, length, invert):
    low, high = bounds
    value = max(low, min(value, high))
    offset = high - value if invert else value - low
    return (offset * (length - 1) + (high - low) // 2) // (high - low)


class TouchReader:
    """Prefer kernel pointer emulation, falling back to one type-B MT contact."""
    def __init__(self, fd, touch, display, config):
        self.touch, self.display = touch, display
        self.x_axis = int(getattr(config, 'swap_xy', False))
        self.invert_x = getattr(config, 'invert_x', False)
        self.invert_y = getattr(config, 'invert_y', False)
        key_bytes = BTN_TOUCH // 8 + 1
        keys = fcntl.ioctl(fd, 0x80004521 | (key_bytes << 16), bytes(key_bytes))  # EVIOCGBIT
        axes = [_axis(fd, i) for i in (0, 1)]
        self.mt = not (keys[-1] & (1 << (BTN_TOUCH % 8))
                       and all(lo < hi for _, lo, hi in axes))
        if self.mt:
            axes = [_axis(fd, i) for i in (_MT_X, _MT_Y)]
        if any(low >= high for _, low, high in axes):
            raise ValueError('Touchscreen needs valid absolute X and Y axis ranges')
        self.bounds = [(lo, hi) for _, lo, hi in axes]
        self.pos = [value for value, _, _ in axes]
        if self.mt:
            self.slot, lo, hi = _axis(fd, _MT_SLOT)
            if lo != 0 or not 0 <= self.slot <= hi < 256:
                raise ValueError('Unsupported multitouch slot range')
            # EVIOCGMTSLOTS initializes coordinates that may be omitted on
            # first contact if identical to the last touch in the same slot.
            def slot_values(code):
                packet = struct.pack('i', code) + bytes(4 * (hi + 1))
                data = fcntl.ioctl(fd, 0x8000450a | (len(packet) << 16), packet)
                return struct.unpack(f'{hi + 2}i', data)[1:]

            self.slots = [list(pair) for pair in zip(slot_values(_MT_X), slot_values(_MT_Y))]
            self.primary = None

    def _multitouch(self, code, value):
        if code == _MT_SLOT:
            self.slot = value
        elif 0 <= self.slot < len(self.slots):
            if code == _TRACKING_ID:
                if value >= 0 and self.primary is None:
                    self.primary = self.slot
                    self.pos = self.slots[self.slot]
                    self.touch.event(EV_KEY, BTN_TOUCH, 1)
                elif value == -1 and self.primary == self.slot:
                    self.primary = None
                    self.touch.event(EV_KEY, BTN_TOUCH, 0)
            elif code in (_MT_X, _MT_Y):
                self.slots[self.slot][code - _MT_X] = value

    def event(self, kind, code, value):
        if kind == EV_ABS:
            if self.mt:
                self._multitouch(code, value)
            elif code in (0, 1):
                self.pos[code] = value
        elif kind == EV_KEY and code == BTN_TOUCH and not self.mt:
            self.touch.event(kind, code, value)
        elif kind == EV_SYN:
            if code == SYN_REPORT:
                # Swap raw axes before applying display-relative inversions.
                ix, iy = self.x_axis, 1 - self.x_axis
                x = _scale(self.pos[ix], self.bounds[ix], self.display.width, self.invert_x)
                y = _scale(self.pos[iy], self.bounds[iy], self.display.height, self.invert_y)
                x, y = self.display.point(x, y)
                self.touch.event(EV_ABS, 0, x)
                self.touch.event(EV_ABS, 1, y)
            elif code == SYN_DROPPED and self.mt:
                self.primary = None
            self.touch.event(kind, code, value)
