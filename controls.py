"""Virtual keyboard output and touch gestures for a Linux console."""
import fcntl
import os
from pathlib import Path
import struct
import subprocess
import time

import layout

MODIFIERS = {29, 42, 56}  # Ctrl, Shift, Alt
EV_SYN, EV_KEY, EV_ABS, EV_REP = 0, 1, 3, 20
SYN_REPORT, SYN_DROPPED = 0, 3
BTN_TOUCH = 330
EVENT = struct.Struct('@llHHi')
UI_SET_EVBIT, UI_SET_KEYBIT = 0x40045564, 0x40045565
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405c5503, 0x5501, 0x5502


def read_events(fd):
    data = os.read(fd, EVENT.size * 64)
    if not data:
        raise OSError('Input device disconnected')
    for _, _, kind, code, value in EVENT.iter_unpack(data):
        yield kind, code, value


class Output:
    """One uinput keyboard for the touch panel and optional hardware buttons."""
    def __init__(self, extra_codes=()):
        if not Path('/dev/uinput').exists():
            subprocess.run(['/sbin/modprobe', 'uinput'], check=True)
            for _ in range(40):
                if Path('/dev/uinput').exists():
                    break
                time.sleep(0.025)
        self.fd = os.open('/dev/uinput', os.O_WRONLY)
        try:
            for event in (EV_KEY, EV_REP):
                fcntl.ioctl(self.fd, UI_SET_EVBIT, event)
            codes = {key for row in layout.ROWS for key, _ in row}
            for code in codes.union(extra_codes):
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            setup = struct.pack('HHHH80sI', 6, 1, 1, 1, b'Console touch keyboard', 0)
            fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except BaseException:
            os.close(self.fd)
            raise

    def send(self, code, down):
        os.write(self.fd, EVENT.pack(0, 0, EV_KEY, code, int(down)) +
                 EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0))

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


class Keys:
    """A tap on a modifier applies to the next key, including a physical button."""
    def __init__(self, send):
        self.send = send
        self.on_key = None
        self.held = {}
        self.mods = set()

    def press(self, source, code):
        if source in self.held or code is None:
            return
        if code in MODIFIERS:
            self.mods.symmetric_difference_update({code})
            return
        if code not in self.held.values():
            if self.on_key:
                self.on_key(code)
            for modifier in sorted(self.mods):
                self.send(modifier, True)
            self.send(code, True)
            for modifier in sorted(self.mods, reverse=True):
                self.send(modifier, False)
        self.held[source] = code
        self.mods.clear()

    def release(self, source):
        code = self.held.pop(source, None)
        if code is not None and code not in self.held.values():
            self.send(code, False)

    def reset(self):
        if self.on_key:
            self.on_key(None)
        for source in list(self.held):
            self.release(source)
        self.mods.clear()

    @property
    def active(self):
        return self.mods.union(self.held.values())


class Touch:
    """Track the driver's first contact, sampling both axes together at SYN_REPORT."""
    def __init__(self, keys, hit, x=0, y=0, *, drag=None, observe=None, swipe=None):
        self.keys, self.hit = keys, hit
        self.pos = [x, y]
        self.drag = drag
        self.swipe = swipe
        self.observe = observe
        self.cancel()

    def cancel(self):
        self.down = self.was_down = False
        self.origin = self.initial = self.preview = None
        self.steady = self.on_space = False

    def event(self, kind, code, value):
        if kind == EV_ABS and code in (0, 1):
            self.pos[code] = value
        elif kind == EV_KEY and code == BTN_TOUCH:
            self.down = bool(value)
        elif kind == EV_SYN and code == SYN_DROPPED:
            self.cancel()
        elif kind == EV_SYN and code == SYN_REPORT:
            if self.down:
                if not self.was_down:
                    # Ignore swipes starting in the terminal. Once tracking,
                    # the finger can leave the keyboard and come back.
                    self.origin = tuple(self.pos)
                    self.initial = self.preview = self.hit(*self.pos)
                    self.steady = self.initial is not None
                    self.on_space = self.initial == 57
                    self.dx = 0
                elif self.initial is not None:
                    self.preview = (self.drag(*self.pos, self.origin, self.initial, self.preview)
                                    if self.drag else self.hit(*self.pos))
                    self.dx = self.pos[0] - self.origin[0]
                    if self.preview != 57:
                        self.on_space = False
                    if (self.preview != self.initial or abs(self.dx) > 5
                            or abs(self.pos[1] - self.origin[1]) > 5):
                        self.steady = False
            elif self.was_down:
                # Release frames may clear the axes. Use the last contact.
                key = self.preview
                # A long stroke entirely within Space is distinct from a
                # short correction. The release frame can reset the axes.
                if self.swipe and self.on_space and abs(self.dx) >= 96:
                    direction = self.dx
                    self.cancel()
                    self.swipe(direction)
                    return
                if self.steady and self.observe is not None:
                    self.observe(key, *self.origin)
                self.cancel()
                if key is not None:
                    self.keys.press('touch', key)
                    self.keys.release('touch')
            self.was_down = self.down
