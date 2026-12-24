"""Hardware-free checks for touchkbd. Uses only Python's standard library."""
import errno
import os
import pty
import signal
import tempfile
import termios
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parent))
import console
import devices
import framebuffer
import controls as c
import layout
import selection
import tui


class ControlsTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.keys = c.Keys(lambda code, down: self.sent.append((code, down)))
        self.touch = c.Touch(self.keys, layout.hit)

    def frame(self, x=None, y=None, *, down=None):
        if down is not None:
            self.touch.event(c.EV_KEY, c.BTN_TOUCH, int(down))
        if x is not None:
            self.touch.event(c.EV_ABS, 0, x)
        if y is not None:
            self.touch.event(c.EV_ABS, 1, y)
        self.touch.event(c.EV_SYN, c.SYN_REPORT, 0)

    def tap(self, x, y):
        self.frame(x, y, down=True)
        self.frame(down=False)

    def test_slide_sends_only_final_key_on_release(self):
        self.frame(88, 336, down=True)  # Q
        self.assertEqual(self.touch.preview, 16)
        self.touch.event(c.EV_ABS, 0, 136)
        self.assertEqual(self.touch.preview, 16)  # Wait for the complete frame.
        self.frame()
        self.assertEqual(self.touch.preview, 17)  # W
        self.frame(y=376)
        self.assertEqual(self.touch.preview, 31)  # S
        self.frame()
        self.assertFalse(self.sent)
        self.touch.event(c.EV_KEY, c.BTN_TOUCH, 0)
        self.assertFalse(self.sent)
        self.frame()
        self.assertIsNone(self.touch.preview)
        self.frame(down=False)
        self.assertEqual(self.sent, [(31, True), (31, False)])
        self.assertFalse(self.keys.held)

    def test_drag_out_to_cancel_or_back_in_to_select(self):
        self.frame(74, 296, down=True)
        self.frame(y=250)
        self.assertIsNone(self.touch.preview)
        self.frame(down=False)
        self.assertFalse(self.sent)
        self.frame(74, 296, down=True)
        self.frame(y=250)
        self.frame(118, 296)
        self.assertEqual(self.touch.preview, 3)
        self.frame(down=False)
        self.assertEqual(self.sent, [(3, True), (3, False)])

    def test_drag_from_terminal_ignored(self):
        self.frame(600, 100, down=True)
        self.frame(y=376)  # Enter
        self.assertIsNone(self.touch.preview)
        self.frame(down=False)
        self.assertFalse(self.sent)

    def test_cancel_discards_pending_key(self):
        self.frame(88, 336, down=True)
        self.touch.cancel()
        self.assertIsNone(self.touch.preview)
        self.frame(x=136)
        self.frame(down=False)
        self.assertFalse(self.sent)
        self.tap(88, 336)
        self.assertEqual(self.sent, [(16, True), (16, False)])

    def test_release_uses_last_contact_and_dropped_events_cancel(self):
        self.frame(88, 336, down=True)
        self.touch.event(c.EV_SYN, c.SYN_DROPPED, 0)
        self.frame(down=False)
        self.assertFalse(self.sent)
        self.frame(88, 336, down=True)
        self.frame(0, 0, down=False)
        self.assertEqual(self.sent, [(16, True), (16, False)])

    def test_modifier_changes_only_on_release(self):
        self.frame(35, 375, down=True)  # Ctrl
        self.frame(y=416)  # Shift
        self.assertEqual(self.touch.preview, 42)
        self.assertFalse(self.keys.mods)
        self.frame(down=False)
        self.assertEqual(self.keys.mods, {42})
        self.frame(88, 336, down=True)
        self.frame(y=100)
        self.frame(down=False)
        self.assertEqual(self.keys.mods, {42})
        self.frame(88, 336, down=True)
        self.frame(x=136)
        self.assertEqual(self.keys.mods, {42})
        self.assertFalse(self.sent)
        self.frame(down=False)
        self.assertEqual(self.sent, [(42, True), (17, True), (42, False), (17, False)])
        self.assertFalse(self.keys.mods)

    def test_output_registers_panel_and_configured_keys(self):
        with patch.object(c.os, 'open', return_value=99), patch.object(c.os, 'close'), \
                patch.object(c.Path, 'exists', return_value=True), patch.object(c.fcntl, 'ioctl') as io:
            output = c.Output({104, 109})
            output.close()
        registered = {call.args[2] for call in io.call_args_list if call.args[1] == c.UI_SET_KEYBIT}
        self.assertEqual(registered, {key for row in layout.ROWS for key, _ in row} | {104, 109})

    def test_ctrl_c_then_plain_c(self):
        self.tap(10, 100)  # Above the keyboard
        self.tap(35, 375)
        self.assertEqual(self.keys.active, {29})
        self.assertFalse(self.sent)
        self.tap(194, 416)
        self.tap(194, 416)
        self.assertEqual(self.sent, [(29, True), (46, True), (29, False), (46, False),
                                     (46, True), (46, False)])
        self.assertFalse(self.keys.active)

    def test_shift_tab_then_reset(self):
        self.tap(40, 416)
        self.keys.press('external', 15)
        self.keys.reset()
        self.keys.release('external')
        self.assertEqual(self.sent, [(42, True), (15, True), (42, False), (15, False)])
        self.assertFalse(self.keys.active)

    def test_shared_hold(self):
        self.keys.press('external', 28)
        self.tap(605, 375)  # Also Enter
        self.assertEqual(self.sent, [(28, True)])
        self.keys.release('external')
        self.assertEqual(self.sent, [(28, True), (28, False)])

    def test_binary_event_frames(self):
        packet = c.EVENT.pack(2, 1, 1, 115, 1) + c.EVENT.pack(2, 1, 0, 0, 0)
        with patch.object(c.os, 'read', return_value=packet):
            self.assertEqual(list(c.read_events(-1)), [(1, 115, 1), (0, 0, 0)])


class LayoutTest(unittest.TestCase):
    def test_map_boundaries_match_hit_testing(self):
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            grid = tui.Grid(-1, 'green')
        model = selection.Selection(lambda: True)
        model.record(46)  # c
        areas = model.areas
        image = grid.render(areas=areas)
        self.assertEqual(len(image), 640 * 208 * 4)
        for y in (335, 376, 416):
            for x in range(1, 639):
                offset = ((y - 272) * 640 + x) * 4
                border = areas.hit(x, y) != areas.hit(x - 1, y)
                self.assertEqual(image[offset:offset+4] == grid.rule, border, (x, y))
        for x in (38, 98, 244, 370):
            for y in range(273, 479):
                offset = ((y - 272) * 640 + x) * 4
                border = areas.hit(x, y) != areas.hit(x, y - 1)
                self.assertEqual(image[offset:offset+4] == grid.rule, border, (x, y))

    def test_map_keeps_key_centers_and_plain_grid(self):
        model = selection.Selection(lambda: True)
        for code in selection.LETTERS:
            model.record(code)
            for row in layout.ROWS:
                for key, width in row:
                    cx, y = layout._key_position(key)
                    self.assertEqual(model.areas.hit(cx, y + 292), key)
        # A known subcommand prefix predicts after a space even on a fresh
        # clone, where the optional word index and GRU helper are absent.
        model.clear()
        for code in (34, 23, 20, 57):  # git + Space
            model.record(code)
        self.assertEqual(model.begin(70, 376), 30)
        model.expire(model.expires)
        self.assertIs(model.areas, selection.PLAIN)
        for y in (272, 315, 316, 355, 356, 395, 396, 435, 436, 479):
            for x in range(layout.WIDTH):
                self.assertEqual(model.areas.hit(x, y), layout.hit(x, y))

    def test_native_key_glyphs_and_large_preview(self):
        font = tuple((255,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            grid = tui.Grid(-1, 'cyan')
        tile = grid.tile(50, 44, False, False, False, False)
        self.assertEqual(sum(row.count(grid.text) for row in tile), 8 * 16)
        self.assertEqual(sum(grid.text in row for row in tile), 16)
        image = grid.render(preview=50)
        # A solid 8x16 source glyph fills a 32px wide preview for M.
        center = (84 * 640 + 370) * 4
        self.assertEqual(image[center-64:center+64], tui.BLACK * 32)

    def test_slide_does_not_accelerate_into_commands(self):
        for key in (16, 25, 30, 38, 44, 50):
            x, top = layout._key_position(key)
            y = top + 272 + layout.PITCH // 2
            for dx in (-selection.STEP, selection.STEP):
                result = selection.drag(x + dx, y, (x, y), key, key)
                self.assertIn(result, selection.LETTERS)

    def test_panel_bounds_and_all_keys(self):
        for x, y in ((-1, 300), (640, 300), (320, 271), (320, 480)):
            self.assertIsNone(layout.hit(x, y))
        expected = set(range(1, 54)) | {56, 57, 103, 105, 106, 108, 111}
        codes = {layout.hit(x, y) for y in range(296, 480, 40) for x in range(640)}
        self.assertEqual(codes, expected)

    def test_render(self):
        normal, shifted = layout.render(), layout.render({42})
        self.assertEqual(len(normal), 640 * 208 * 4)
        self.assertEqual(len(shifted), len(normal))
        self.assertNotEqual(shifted, normal)
        self.assertNotEqual(layout.render({28}), normal)

    def test_preview_position_and_label(self):
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            grid = tui.Grid(-1, 'cyan')
        stride = layout.WIDTH * 4
        for render in (grid.render, layout.render):
            plain = render()
            for row, keys in enumerate(layout.ROWS):
                start = (layout.PAD + row * layout.PITCH) * stride
                end = start + layout.PITCH * stride
                for code, _ in keys:
                    with self.subTest(render=render, key=code):
                        # Ctrl, Shift and Alt must preview without activating.
                        image = render(preview=code)
                        self.assertEqual(len(image), layout.HEIGHT * stride)
                        self.assertNotEqual(image[start:end], plain[start:end])
                        if row == 0:
                            self.assertEqual(image[:start], plain[:start])
                            self.assertNotEqual(image[end:], plain[end:])
                        else:
                            self.assertNotEqual(image[:start], plain[:start])
                            self.assertEqual(image[end:], plain[end:])
            # Compare only the part inside the bubble for the shifted 1 key.
            area = slice(64 * stride, 104 * stride)
            def label(active):
                rows = render(active, preview=2)[area]
                return b''.join(rows[i+56*4:i+92*4] for i in range(0, len(rows), stride))
            self.assertNotEqual(label(set()), label({42}))

    def test_tui_palettes(self):
        # A distinct bitmap per character lets us check the shifted glyphs
        # without requiring a physical text console.
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            samples = set()
            for name in tui.PALETTES:
                renderer = tui.Grid(-1, name)
                plain = renderer.render()
                samples.add(plain)
                self.assertEqual(len(plain), 640 * 208 * 4)
                self.assertEqual(plain[:640*4*4], bytes(640*4*4))
                self.assertNotEqual(plain, renderer.render({29}))
                # The Q row changes even though Shift is on another row.
                section = slice(44 * 640 * 4, 84 * 640 * 4)
                self.assertNotEqual(plain[section], renderer.render({42})[section])
                self.assertEqual(plain, renderer.render())
            self.assertEqual(len(samples), len(tui.PALETTES))


class SessionTest(unittest.TestCase):
    """Use a real pseudoterminal and an in-memory stand-in for the 640×480 panel."""
    def setUp(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        termios.tcsetwinsize(slave, (30, 80))
        with patch.object(console.os, 'open', return_value=slave), \
                patch.object(console.Console, 'active', return_value=True):
            self.tty = console.Console('/dev/tty1')
        display = framebuffer.Display.from_size(640, 480)
        self.enterContext(patch.object(framebuffer, 'Display', return_value=display))
        self.pixels = tempfile.TemporaryFile()
        self.addCleanup(self.pixels.close)
        self.pixels.write(b'x' * display.length)
        self.pixels.flush()
        self.sent = []
        self.keys = c.Keys(lambda key, value: self.sent.append((key, value)))
        self.keyboard = console.Keyboard(self.tty, self.keys)
        self.enterContext(patch.object(console, 'notify'))
        self.enterContext(patch.object(self.tty, 'active', return_value=True))
        self.enterContext(patch.object(devices, 'open_event', side_effect=lambda spec: os.dup(master)))
        self.enterContext(patch.object(devices, 'TouchReader',
                                      side_effect=lambda fd, touch, display, config: touch))
        self.enterContext(patch.object(console, 'open',
                                      side_effect=lambda *a, **k: os.fdopen(os.dup(self.pixels.fileno()), 'r+b')))
        self.addCleanup(self.keyboard.hide)

    def contact(self, x, y=416, down=None):
        panel = self.keyboard.panel
        if down is not None:
            panel.touch.event(c.EV_KEY, c.BTN_TOUCH, int(down))
        panel.touch.event(c.EV_ABS, 0, x)
        panel.touch.event(c.EV_ABS, 1, y)
        panel.touch.event(c.EV_SYN, c.SYN_REPORT, 0)
        panel.draw()
        return panel.touch.preview

    def type_c(self):
        self.contact(194, down=True)
        self.contact(194, down=False)

    def test_ctrl_edge_favors_a_when_typing(self):
        self.keyboard.show()
        self.type_c()
        self.assertEqual(self.contact(61, 376, True), 30)
        self.assertEqual(self.contact(67, 376), 30)  # moving towards A
        self.assertEqual(self.sent, [(46, True), (46, False)])
        self.assertFalse(self.keys.mods)
        self.contact(67, 376, False)
        self.assertEqual(self.sent, [(46, True), (46, False), (30, True), (30, False)])
        self.assertFalse(self.keys.mods)
        self.assertEqual(self.keyboard.panel.selection.context, 'ca')

    def test_ctrl_edge_slide_to_intentional_shortcut(self):
        self.keyboard.show()
        self.type_c()
        self.assertEqual(self.contact(61, 376, True), 30)
        self.assertEqual(self.contact(38, 376), 29)
        self.assertFalse(self.keys.mods)
        self.contact(38, 376, False)
        self.assertEqual(self.keys.mods, {29})
        self.type_c()
        self.assertEqual(self.sent, [(46, True), (46, False),
                                     (29, True), (46, True), (29, False), (46, False)])
        self.assertFalse(self.keys.mods)

    def test_ctrl_center_stays_ctrl_when_typing(self):
        self.keyboard.show()
        self.type_c()
        self.assertEqual(self.contact(38, 376, True), 29)
        self.contact(38, 376, False)
        self.assertEqual(self.keys.mods, {29})
        self.assertEqual(self.sent, [(46, True), (46, False)])

    def test_ctrl_edge_stays_ctrl_at_login_or_hidden_input(self):
        for condition in ('at_login', 'hidden_input'):
            with self.subTest(condition=condition), patch.object(self.tty, condition, return_value=True):
                self.keyboard.show()
                self.sent.clear()
                self.type_c()
                self.assertEqual(self.contact(61, 376, True), 29)
                self.contact(61, 376, False)
                self.assertEqual(self.keys.mods, {29})
                self.assertEqual(self.sent, [(46, True), (46, False)])
                self.keyboard.hide()

    def test_short_slide_m_to_n_and_back(self):
        self.keyboard.show()
        self.assertEqual(self.contact(370, down=True), 50)
        self.assertEqual(self.contact(365), 50)
        self.assertEqual(self.contact(358), 49)
        self.assertEqual(self.contact(361), 49)  # small drift
        self.assertEqual(self.contact(368), 50)
        self.assertEqual(self.contact(358), 49)
        self.assertFalse(self.sent)
        self.contact(358, down=False)
        self.assertEqual(self.sent, [(49, True), (49, False)])
        self.assertEqual(self.contact(312, down=True), 49)
        self.assertEqual(self.contact(324), 50)
        self.assertEqual(self.contact(370), 50)
        self.assertEqual(self.contact(414), 51)  # drag farther to comma
        self.contact(414, down=False)
        self.assertEqual(self.sent[-2:], [(51, True), (51, False)])

    def test_predict_border_then_drag_to_override(self):
        self.keyboard.show()
        self.contact(424, 336, True)  # i
        self.contact(424, 336, False)
        panel = self.keyboard.panel
        self.assertEqual(panel.selection.context, 'i')
        self.assertEqual(self.contact(349, down=True), 49)  # favor N just inside M
        self.assertEqual(self.contact(351), 49)
        self.assertEqual(self.contact(363), 50)  # correct to M
        self.assertEqual(panel.selection.context, 'i')
        self.contact(363, down=False)
        self.assertEqual(panel.selection.context, 'im')
        self.assertEqual(self.sent, [(23, True), (23, False), (50, True), (50, False)])
        self.keys.press('external', 14)  # Backspace
        self.keys.release('external')
        self.assertEqual(panel.selection.context, 'i')
        self.assertEqual(self.contact(370, down=True), 50)  # center always wins
        self.contact(370, 200)
        self.contact(370, 200, False)
        self.assertEqual(panel.selection.context, 'i')
        self.keys.press('external', 108)  # Arrow down
        self.assertEqual(panel.selection.context, '')

    def test_prediction_context_boundaries(self):
        self.keyboard.show()
        model = self.keyboard.panel.selection
        for code in (35, 18, 38, 38):  # hell
            model.record(code)
        self.assertEqual(model.context, 'ell')
        self.assertEqual(model.begin(498, 336), 24)  # O instead of nearby P
        model.record(57)
        self.assertFalse(model.context)
        for code in (46, 24, 50):
            model.record(code)
        self.assertEqual(model.begin(347, 416), 50)  # com -> m
        self.assertEqual(model.begin(340, 416), 50)  # strong prediction reaches further
        self.assertEqual(model.begin(333, 416), 49)  # intentional N
        model.expire(model.expires)
        self.assertFalse(model.context)
        for code in (20, 35):
            model.record(code)
        self.assertEqual(model.begin(156, 336), 18)  # th -> e
        self.assertEqual(model.begin(180, 357), 18)  # same across rows
        self.keys.press('touch', 29)  # Ctrl shortcut
        self.assertEqual(model.begin(156, 336), 17)
        self.assertFalse(model.context)

    def test_paint_toggle_and_restore(self):
        self.keyboard.show()
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (17, 80))
        self.pixels.seek(0)
        self.assertEqual(self.pixels.read(272 * 640 * 4), b'x' * (272 * 640 * 4))
        self.assertEqual(self.pixels.read(), layout.render())
        self.keys.press('external', 28)
        self.keyboard.hide()
        self.assertEqual(self.sent, [(28, True), (28, False)])
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (30, 80))
        self.keyboard.show()
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (17, 80))

    def test_tui_touch_and_restore(self):
        self.keyboard.palette = 'green'
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            self.keyboard.show()
        panel = self.keyboard.panel
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (17, 80))
        initial = panel.pixels[:]
        for event in [(3, 0, 605), (3, 1, 375), (1, c.BTN_TOUCH, 1), (0, 0, 0)]:
            panel.touch.event(*event)
        panel.draw()
        self.assertNotEqual(initial, panel.pixels[:])
        self.assertFalse(self.sent)
        self.assertEqual(initial[:272*640*4], panel.pixels[:272*640*4])
        for event in [(3, 0, 100), (0, 0, 0)]:  # Slide from Enter to A.
            panel.touch.event(*event)
        panel.draw()
        self.assertEqual(panel.pixels[272*640*4:], panel.grid.render(preview=30))
        self.assertFalse(self.sent)
        for event in [(1, c.BTN_TOUCH, 0), (0, 0, 0)]:
            panel.touch.event(*event)
        panel.draw()
        self.assertEqual(initial, panel.pixels[:])
        self.assertEqual(self.sent, [(30, True), (30, False)])
        self.keyboard.hide()
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (30, 80))

    def test_hide_discards_touch(self):
        self.keyboard.show()
        touch = self.keyboard.panel.touch
        for event in [(3, 0, 605), (3, 1, 375), (1, c.BTN_TOUCH, 1), (0, 0, 0)]:
            touch.event(*event)
        self.assertEqual(touch.preview, 28)
        self.keyboard.hide()
        self.assertIsNone(touch.preview)
        self.keyboard.show()
        for event in [(1, c.BTN_TOUCH, 0), (0, 0, 0)]:
            self.keyboard.panel.touch.event(*event)
        self.assertFalse(self.sent)
        self.assertEqual(self.keyboard.panel.pixels[272*640*4:], layout.render())

    def test_canonical_password_prompt_and_raw_application(self):
        self.keyboard.show()
        panel = self.keyboard.panel
        initial = panel.pixels[:]
        attrs = termios.tcgetattr(self.tty.fd)
        attrs[3] = (attrs[3] | termios.ICANON) & ~termios.ECHO
        termios.tcsetattr(self.tty.fd, termios.TCSANOW, attrs)
        self.contact(424, 336, True)
        self.assertNotEqual(initial, panel.pixels[:])
        self.assertFalse(self.sent)
        self.contact(424, 336, False)
        self.assertFalse(panel.selection.context)
        self.assertEqual(self.contact(349, down=True), 50)
        self.contact(349, down=False)
        self.assertFalse(panel.selection.context)
        attrs[3] &= ~termios.ICANON
        termios.tcsetattr(self.tty.fd, termios.TCSANOW, attrs)
        self.contact(424, 336, True)
        self.assertNotEqual(initial, panel.pixels[:])
        self.contact(424, 336, False)
        self.assertEqual(panel.selection.context, 'i')

    def test_learn_only_from_clean_taps_and_drop_context_when_disabled(self):
        self.keyboard.palette = 'green'
        self.keyboard.mapped = True
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            self.keyboard.show()
            panel = self.keyboard.panel
            model = panel.selection
            with patch.object(model.calibration, 'observe') as sample:
                # Drag to another letter and return. A correction is not a sample.
                self.contact(370, down=True)
                self.contact(326)
                self.contact(370)
                self.contact(370, down=False)
                sample.assert_not_called()
                with patch.object(self.tty, 'at_login', return_value=True):
                    self.type_c()
                    sample.assert_not_called()
                    self.assertFalse(model._line)
            for _ in range(14):
                self.contact(201, down=True)
                self.contact(201, down=False)
            self.assertGreater(model.areas.offset[0], 0)
            self.assertEqual(model.areas.offset, model.calibration.offset)
            self.keyboard.toggle_prediction()
            self.assertEqual(model.calibration.offset, (0, 0))
            self.assertFalse(model._line)
            self.type_c()
            self.assertFalse(model._line)
            self.assertIs(model.areas, selection.PLAIN)
            self.assertEqual(model.begin(61, 376), 29)
            self.keyboard.hide()
            self.keyboard.show()
            self.assertFalse(self.keyboard.panel.selection.enabled)
            self.keyboard.toggle_prediction()
            self.type_c()
            self.assertEqual(self.keyboard.panel.selection.context, 'c')

    def test_already_closed_console(self):
        with patch.object(self.tty, 'resize', side_effect=termios.error(errno.EIO, 'hung up')):
            self.tty.restore()
        with patch.object(self.tty, 'resize', side_effect=termios.error(errno.EINVAL, 'unknown')):
            with self.assertRaises(termios.error):
                self.tty.restore()

    def test_login_shows_preview_without_prediction(self):
        self.tty.login = True
        self.keyboard.palette = 'cyan'
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font), \
                patch.object(self.tty, 'at_login', return_value=True):
            self.keyboard.show()
            panel = self.keyboard.panel
            original = panel.pixels[:]
            for event in [(3, 0, 100), (3, 1, 375), (1, c.BTN_TOUCH, 1), (0, 0, 0)]:
                panel.touch.event(*event)
            panel.draw()
            self.assertNotEqual(original, panel.pixels[:])
            self.assertEqual(panel.pixels[272*640*4:], panel.grid.render(preview=30))
            self.assertFalse(self.sent)
            for event in [(1, c.BTN_TOUCH, 0), (0, 0, 0)]:
                panel.touch.event(*event)
            self.assertEqual(self.sent, [(30, True), (30, False)])
            self.assertFalse(panel.selection.context)
            panel.draw()
            self.assertEqual(original, panel.pixels[:])
            self.keys.press('touch', 42)
            panel.draw()
            self.assertNotEqual(original, panel.pixels[:])

    def test_login_has_no_session_owner_and_can_reopen(self):
        self.keyboard.config.bindings = {(114,): 'toggle', (114, 115): 'stop'}
        events = [(1, 114, 1), (1, 114, 0), (1, 114, 1), (1, 115, 1)]
        steps = iter(([10], [10]))
        def wake(readers, *args):
            self.assertNotIn(None, readers)
            return next(steps), [], []

        with patch.object(console.select, 'select', side_effect=wake), \
                patch.object(signal, 'signal') as signals, \
                patch.object(self.tty, 'at_login', return_value=True), \
                patch.object(c, 'read_events') as read:
            def batch(fd):
                if batch.first:
                    batch.first = False
                    return events
                self.assertIsNotNone(self.keyboard.panel)
                signals.call_args_list[0].args[1]()
                return []
            batch.first = True
            read.side_effect = batch
            console.run(self.tty, None, 10, self.keys, self.keyboard)
        self.assertFalse(self.sent)

    def test_recover_reduced_size_after_hangup(self):
        termios.tcsetwinsize(self.tty.fd, (17, 80))
        with patch.object(console.os, 'open', return_value=self.tty.fd):
            login = console.Console('/dev/tty1', login=True)
        login.active = lambda: True
        keyboard = console.Keyboard(login, self.keys, 'green')
        with patch.object(tui, 'console_font', return_value=(tuple((n,) * 16 for n in range(128)), 8)):
            keyboard.show()
        keyboard.hide()
        self.assertEqual(login.size, (30, 80))
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (30, 80))

    def test_tui_palette_buttons(self):
        self.keyboard.palette = 'cyan'
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            self.keyboard.show()
            first = self.keyboard.panel.pixels[:]
            self.keyboard.cycle_palette(-1)
            self.assertEqual(self.keyboard.palette, 'green')
            self.assertNotEqual(first, self.keyboard.panel.pixels[:])
            self.keyboard.hide()
            self.keyboard.cycle_palette(1)
            self.assertEqual(self.keyboard.palette, 'green')
            self.keyboard.show()
            self.keyboard.cycle_palette(1)
            self.assertEqual(self.keyboard.palette, 'cyan')
            self.assertEqual(first, self.keyboard.panel.pixels[:])
        self.assertFalse(self.sent)

    def test_touch_map_toggle_and_refresh(self):
        self.keyboard.palette = 'green'
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            self.keyboard.show()
            panel = self.keyboard.panel
            plain = panel.pixels[:]
            self.keyboard.toggle_map()
            static = panel.pixels[:]
            self.assertNotEqual(static, plain)
            self.type_c()
            self.assertNotEqual(panel.pixels[:], static)
            self.assertEqual(panel.pixels[272*640*4:], panel.grid.render(areas=panel.selection.areas))
            self.keyboard.toggle_map()
            self.assertEqual(panel.pixels[:], plain)
            self.assertEqual(panel.selection.begin(61, 376), 30)
            self.keyboard.toggle_map()
            panel.selection.expire(panel.selection.expires)
            panel.draw()
            self.assertEqual(panel.pixels[:], static)
            self.keyboard.hide()
            self.keyboard.show()
            self.assertEqual(self.keyboard.panel.pixels[:], static)
        self.assertEqual(self.sent, [(46, True), (46, False)])

    def test_shutdown_on_release_failure(self):
        self.keyboard.show()
        with patch.object(self.keys, 'reset', side_effect=OSError('lost uinput')):
            with self.assertRaises(OSError):
                self.keyboard.hide()
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (30, 80))

    def test_switch_console_and_logout(self):
        self.keyboard.config.bindings = {(115,): 28}
        # Generate the same A press while active, suspended, and active again.
        steps = iter([(True, [10]), (False, [10]), (False, [10]),
                      (True, []), (True, [10]), (True, [9])])

        def wake(*args):
            is_active, ready = next(steps)
            if not is_active and self.keyboard.panel:
                # Leave the console with a pending 'a' and lift after returning.
                self.old_touch = self.keyboard.panel.touch
                for event in [(3, 0, 100), (3, 1, 375), (1, c.BTN_TOUCH, 1), (0, 0, 0)]:
                    self.old_touch.event(*event)
                self.assertEqual(self.old_touch.preview, 30)
            elif is_active and hasattr(self, 'old_touch') and self.keyboard.panel:
                self.assertIsNone(self.old_touch.preview)
                for event in [(1, c.BTN_TOUCH, 0), (0, 0, 0)]:
                    self.keyboard.panel.touch.event(*event)
            self.tty.active.return_value = is_active
            return ready, [], []

        with patch.object(console.select, 'select', side_effect=wake), \
                patch.object(signal, 'signal'), \
                patch.object(c, 'read_events', return_value=[(1, 115, 1), (1, 115, 0)]):
            console.run(self.tty, 9, 10, self.keys, self.keyboard)
        self.keyboard.hide()
        self.assertEqual(self.sent, [(28, True), (28, False)] * 2)
        self.assertEqual(termios.tcgetwinsize(self.tty.fd), (30, 80))

    def test_touch_only_login(self):
        def wake(readers, *args):
            self.assertEqual(readers, [self.keyboard.panel.touch_fd])
            return readers, [], []

        events = [(3, 0, 605), (3, 1, 375), (1, c.BTN_TOUCH, 1), (0, 0, 0),
                  (1, c.BTN_TOUCH, 0), (0, 0, 0)]
        with patch.object(console.select, 'select', side_effect=wake), \
                patch.object(signal, 'signal') as signals, \
                patch.object(c, 'read_events') as read:
            def batch(fd):
                signals.call_args_list[0].args[1]()
                return events
            read.side_effect = batch
            console.run(self.tty, None, None, self.keys, self.keyboard)
        self.assertEqual(self.sent, [(28, True), (28, False)])

    def test_disconnected_button_device_restores_hidden_keyboard(self):
        self.keyboard.config.bindings = {(115,): 'toggle'}
        def wake(readers, *args):
            if wake.step == 1:
                self.assertIsNone(self.keyboard.panel)
            if wake.step == 2:
                self.assertIsNotNone(self.keyboard.panel)
                self.assertNotIn(10, readers)
                return [9], [], []
            wake.step += 1
            return [10], [], []
        wake.step = 0
        with patch.object(console.select, 'select', side_effect=wake), \
                patch.object(signal, 'signal'), patch.object(console, 'print'), \
                patch.object(c, 'read_events', side_effect=[[(1, 115, 1)], OSError('disconnected')]):
            console.run(self.tty, 9, 10, self.keys, self.keyboard)
        self.assertFalse(self.sent)

    def test_swipes_inside_space_and_short_correction(self):
        self.keyboard.palette = 'green'
        font = tuple((n,) * 16 for n in range(128)), 8
        with patch.object(tui, 'console_font', return_value=font):
            self.keyboard.show()
        self.contact(400, 460, True)
        self.contact(225, 460)
        self.assertFalse(self.keyboard.mapped)
        self.contact(0, 0, False)
        self.assertTrue(self.keyboard.mapped)
        self.contact(225, 460, True)
        self.contact(400, 460)
        self.contact(0, 0, False)
        self.assertFalse(self.keyboard.smart)
        self.assertFalse(self.sent)
        self.contact(320, 460, True)
        self.contact(355, 460)
        self.contact(355, 460, False)
        self.assertEqual(self.sent, [(57, True), (57, False)])
        self.contact(220, 460, True)
        self.contact(330, 416)
        self.contact(400, 460)
        self.contact(400, 460, False)
        self.assertFalse(self.keyboard.smart)
        self.assertEqual(self.sent, [(57, True), (57, False)] * 2)


if __name__ == '__main__':
    unittest.main()
