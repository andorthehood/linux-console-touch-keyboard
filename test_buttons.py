"""Button and parsing tests with no real input devices."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))
import buttons


class ConfigTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'settings.toml'

    def parse(self, text):
        self.path.write_text(text, encoding='utf-8')
        return buttons.load(self.path)

    def test_empty_defaults(self):
        default = buttons.Config()
        self.assertEqual(buttons.load(self.path), default)
        self.assertEqual(self.parse(''), default)
        self.assertEqual(buttons.load(HERE / 'touchkbd.example.toml'), default)
        self.assertEqual(default.touch, 'auto')
        self.assertIsNone(default.device)
        self.assertEqual(default.bindings, {})
        self.assertEqual(default.keycodes, set())
        self.assertFalse(any((default.invert_x, default.invert_y, default.swap_xy)))

    def test_devices_and_codes(self):
        cfg = self.parse("""
            [touch]
            device = "/dev/input/by-path/screen-event"
            swap_xy = true
            invert_y = true
            [buttons]
            device = "Physical Buttons"
            [buttons.bindings]
            "115" = "toggle"
            "115+114" = "stop"
            "116" = 28
            "117+118" = 106
        """)
        self.assertEqual(cfg.touch, '/dev/input/by-path/screen-event')
        self.assertEqual(cfg.device, 'Physical Buttons')
        self.assertEqual((cfg.swap_xy, cfg.invert_x, cfg.invert_y), (True, False, True))
        self.assertEqual(cfg.bindings, {(115,): 'toggle', (114, 115): 'stop',
                                       (116,): 28, (117, 118): 106})
        self.assertEqual(cfg.keycodes, {28, 106})

    def test_invalid_settings(self):
        for invalid in (
            '[touch', 'typo = true', 'touch = "test"', 'touch.devce = "auto"',
            'touch.device = 5', 'buttons.device = " "', 'touch.device = "/tmp/input"',
            'touch.device = "/dev/input/../bad"', 'touch.invert_x = 1',
            'touch.swap_xy = "true"', 'buttons.bindings = []',
            'buttons.bindings."100" = "stop"', 'buttons.device = "auto"',
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'settings.toml'):
                self.parse(invalid)

    def test_invalid_bindings(self):
        for invalid in (
            '"1+2+3" = 12', '"a" = 12', '"1+1" = 30', '"0" = 30',
            '"768" = 20', '"1" = true', '"1" = -1', '"1" = 768',
            '"1" = "echo test"', '"1" = ["toggle"]', '"1+2" = 12\n"2+1" = 14',
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.parse('buttons.device = "Keys"\n[buttons.bindings]\n' + invalid)


class ButtonsTest(unittest.TestCase):
    def setUp(self):
        self.keys = Mock()
        self.pad = buttons.Buttons(self.keys, {
            (114,): 'toggle', (115,): 'redraw', (115, 114): 'stop',
            (116,): 28, (117,): 105, (117, 118): 106, (119,): 'toggle-map',
        })

    def test_chord_suppresses_singles(self):
        for first, last in ((114, 115), (115, 114)):
            self.assertIsNone(self.pad.event(first, 1))
            self.assertEqual(self.pad.event(last, 1), 'stop')
            self.assertIsNone(self.pad.event(last, 2))
            self.assertIsNone(self.pad.event(last, 1))
            self.assertIsNone(self.pad.event(first, 0))
            self.assertIsNone(self.pad.event(last, 0))
        self.assertEqual(self.keys.mock_calls, [])

    def test_action_timing(self):
        self.assertIsNone(self.pad.event(114, 1))
        self.assertIsNone(self.pad.event(114, 2))
        self.assertEqual(self.pad.event(114, 0), 'toggle')
        self.assertIsNone(self.pad.event(114, 0))
        self.assertEqual(self.pad.event(119, 1), 'toggle-map')
        self.assertIsNone(self.pad.event(119, 2))
        self.assertIsNone(self.pad.event(119, 0))

    def test_key_holds_until_release(self):
        for value in (1, 1, 2, 2):
            self.assertIsNone(self.pad.event(116, value))
        self.assertEqual(self.keys.mock_calls, [call.press(('button', 116), 28)])
        self.pad.event(116, 0)
        self.keys.release.assert_called_once_with(('button', 116))

    def test_deferred_single_and_held_chord(self):
        self.pad.event(117, 1)
        self.assertEqual(self.keys.mock_calls, [])
        self.pad.event(117, 0)
        self.assertEqual(self.keys.mock_calls, [
            call.press(('button', 117), 105), call.release(('button', 117))])
        self.keys.reset_mock()
        self.pad.event(117, 1)
        self.pad.event(118, 1)
        self.assertEqual(self.keys.mock_calls, [call.press(('button', 117, 118), 106)])
        self.pad.event(117, 0)
        self.pad.event(118, 0)
        self.assertEqual(self.keys.mock_calls, [
            call.press(('button', 117, 118), 106), call.release(('button', 117, 118))])

    def test_reset_discards_pending_and_releases_keys(self):
        for code in (114, 116, 117, 999):
            self.assertIsNone(self.pad.event(code, 1))
        self.pad.reset()
        self.pad.reset()
        for code in (114, 116, 117, 999):
            self.assertIsNone(self.pad.event(code, 0))
        self.assertEqual(self.keys.mock_calls, [
            call.press(('button', 116), 28), call.release(('button', 116))])


if __name__ == '__main__':
    unittest.main()
