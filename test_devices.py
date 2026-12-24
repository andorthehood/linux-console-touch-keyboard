"""Simulated sysfs, evdev descriptors and display geometry. No hardware needed."""
import os
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import controls
import devices


def bitmap(*bits):
    value = sum(1 << bit for bit in bits)
    count = 8 * struct.calcsize('L')
    words = []
    while value:
        words.insert(0, format(value & ((1 << count) - 1), 'x'))
        value >>= count
    return ' '.join(words) or '0'


class DeviceTest(unittest.TestCase):
    def setUp(self):
        self.files = {}
        self.events = []
        self.enterContext(patch.object(Path, 'glob', return_value=self.events))
        self.enterContext(patch.object(Path, 'read_text', new=lambda path: self.files[path]))

    def event(self, name, direct=True, mt=False):
        event = Path('/sys/class/input') / f'event{len(self.events)}'
        self.events.append(event)
        node = event / 'device'
        self.files[node / 'name'] = name + '\n'
        self.files[node / 'properties'] = bitmap(1 if direct else 0)
        self.files[node / 'capabilities/abs'] = bitmap(47, 53, 54, 57) if mt else bitmap(0, 1)
        self.files[node / 'capabilities/key'] = bitmap() if mt else bitmap(330)
        return Path('/dev/input') / event.name

    def test_auto_and_explicit_names(self):
        pad = self.event('Trackpad', direct=False)
        screen = self.event('Panel')
        self.assertEqual(devices.resolve('Trackpad'), pad)
        self.assertEqual(devices.resolve('auto'), screen)
        self.event('Panel', mt=True)
        for spec in ('auto', 'Panel'):
            with self.assertRaisesRegex(ValueError, 'Multiple'):
                devices.resolve(spec)

    def test_auto_requires_direct_touch(self):
        self.event('Mouse', direct=False)
        self.event('Pen')
        self.files[self.events[-1] / 'device/capabilities/key'] = bitmap()
        with self.assertRaises(FileNotFoundError):
            devices.resolve('auto')
        panel = self.event('Multitouch', mt=True)
        self.assertEqual(devices.resolve('auto'), panel)

    def test_login_device_selection(self):
        touch = self.event('Screen')
        buttons = self.event('Auxiliary buttons', direct=False)
        config = SimpleNamespace(touch='auto', device='Auxiliary buttons', bindings={})
        self.assertEqual(devices.selected(config), {'touch': touch})
        config.bindings = {(256,): 28}
        self.assertEqual(devices.selected(config), {'touch': touch, 'buttons': buttons})
        config.device = 'Screen'
        with self.assertRaisesRegex(ValueError, 'separate'):
            devices.selected(config)

    def test_login_prefers_safe_alias(self):
        screen = Path('/dev/input/event12')
        link = Path('/dev/input/by-id/screen-event')
        self.assertEqual(devices.stable_path(screen), screen)
        self.events.extend([Path('/dev/input/by-id/bad%name'), link])
        with patch.object(Path, 'resolve', return_value=screen):
            self.assertEqual(devices.stable_path(screen), link)

    def test_paths_and_nonblocking_open(self):
        with patch.object(Path, 'resolve', return_value=Path('/dev/input/event12')), \
                patch.object(os, 'open', return_value=77) as opened:
            for spec in ('/dev/input/event12', '/dev/input/by-path/panel', '/dev/input/by-id/screen'):
                self.assertEqual(devices.open_event(spec), 77)
                path, flags = opened.call_args.args
                self.assertEqual(path, Path('/dev/input/event12'))
                self.assertTrue(flags & os.O_NONBLOCK)
        for target in ('/dev/tty0', '/dev/input/event3.bak', '/tmp/event2'):
            with patch.object(Path, 'resolve', return_value=Path(target)):
                with self.assertRaises(ValueError):
                    devices.resolve('/dev/input/by-id/screen')


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        keys = controls.Keys(lambda code, down: self.sent.append((code, down)))
        self.touch = controls.Touch(keys, lambda x, y: 30 if x < 320 else 31)
        self.display = SimpleNamespace(width=1279, height=959, point=lambda x, y: (x // 2, y // 2))
        self.config = SimpleNamespace(swap_xy=False, invert_x=False, invert_y=False)
        self.axes = {0: (300, 100, 500), 1: (400, -100, 400)}
        self.enterContext(patch.object(devices.fcntl, 'ioctl', side_effect=self.ioctl))

    def ioctl(self, fd, op, arg):
        if op == 0x802a4521:
            return (1 << 330 if 0 in self.axes else 0).to_bytes(42, 'little')
        if op == 0x800c450a:
            axis, = struct.unpack_from('i', arg)
            return struct.pack('iii', axis, 0, 250)
        return struct.pack('6i', *self.axes.get(op - 0x80184540, (0, 0, 0)), 0, 0, 0)

    def frame(self, *events):
        for event in events:
            self.reader.event(*event)
        self.reader.event(0, 0, 0)

    def test_initial_axes_movement_and_release(self):
        self.reader = devices.TouchReader(-1, self.touch, self.display, self.config)
        self.frame((1, 330, 1))
        self.assertEqual(self.touch.pos, [319, 479])
        self.assertEqual(self.touch.preview, 30)
        self.frame((3, 0, 600), (3, 1, -101))
        self.assertEqual(self.touch.pos, [639, 0])
        self.assertEqual(self.touch.preview, 31)
        self.assertFalse(self.sent)
        self.frame((1, 330, 0))
        self.assertEqual(self.sent, [(31, True), (31, False)])

    def test_swap_before_inversion(self):
        self.config.swap_xy = self.config.invert_x = self.config.invert_y = True
        self.reader = devices.TouchReader(-1, self.touch, self.display, self.config)
        self.frame((3, 0, 100), (1, 330, 1))
        self.assertEqual(self.touch.pos, [0, 479])
        self.frame((3, 1, -100))
        self.assertEqual(self.touch.pos, [639, 479])

    def test_bad_axis_range(self):
        self.axes[1] = (0, 0, 0)
        with self.assertRaisesRegex(ValueError, 'axis ranges'):
            devices.TouchReader(-1, self.touch, self.display, self.config)

    def test_dropped_contact_does_not_commit(self):
        self.reader = devices.TouchReader(-1, self.touch, self.display, None)
        self.frame((1, 330, 1))
        self.assertEqual(self.touch.preview, 30)
        self.frame((0, controls.SYN_DROPPED, 0))
        self.frame((1, 330, 0))
        self.assertFalse(self.sent)

    def test_mt_primary_slot_and_second_finger(self):
        self.axes = {47: (1, 0, 1), 53: (0, 0, 1000), 54: (0, 0, 1000)}
        self.reader = devices.TouchReader(-1, self.touch, self.display, self.config)
        self.frame((3, 57, 123), (3, 54, 1000))
        self.assertEqual(self.touch.pos, [160, 479])
        self.frame((3, 47, 0), (3, 57, 124), (3, 53, 1000))
        self.assertEqual(self.touch.preview, 30)
        self.frame((3, 47, 1), (3, 53, 800))
        self.assertEqual(self.touch.preview, 31)
        self.assertFalse(self.sent)
        self.frame((3, 57, -1))
        self.frame((3, 47, 0), (3, 57, -1))
        self.assertEqual(self.sent, [(31, True), (31, False)])


if __name__ == '__main__':
    unittest.main()
