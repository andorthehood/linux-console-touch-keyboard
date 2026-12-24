"""Framebuffer keyboard for a Linux login console or a single login session."""
import contextlib
import errno
import fcntl
import mmap
import os
from pathlib import Path
import re
import select
import signal
import socket
import struct
import sys
import termios
import time

sys.path.append(str(Path(__file__).resolve().parent))
import buttons
import controls as ctl
import devices
import framebuffer
import layout
import selection
import tui

VT_GETSTATE, KDGETMODE = 0x5603, 0x4B3B


def notify(status):
    address = os.environ.get('NOTIFY_SOCKET')
    if address:
        if address.startswith('@'):
            address = '\0' + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(('READY=1\nSTATUS=' + status).encode(), address)
    print(status, flush=True)


class Console:
    def __init__(self, path, login=False):
        if not re.fullmatch('/dev/tty[1-9][0-9]?', path):
            raise ValueError('Expected a local virtual console')
        self.number = int(path[8:])
        self.login = login
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        try:
            self.size = termios.tcgetwinsize(self.fd)
            if (not self.login and not self.active()) or min(self.size) <= 0:
                raise RuntimeError('Start from the active text console')
        except BaseException:
            os.close(self.fd)
            raise

    def active(self):
        state = fcntl.ioctl(self.fd, VT_GETSTATE, bytes(6))
        mode = fcntl.ioctl(self.fd, KDGETMODE, bytes(4))
        return struct.unpack_from('H', state)[0] == self.number and not any(mode)

    def resize(self, size):
        if termios.tcgetwinsize(self.fd) != size:
            termios.tcsetwinsize(self.fd, size)
            if termios.tcgetwinsize(self.fd) != size:
                raise RuntimeError('Console did not accept the requested size')

    def restore(self):
        try:
            self.resize(self.size)
        except termios.error as exc:
            # At logout or reboot the kernel may have already hung up this VT.
            if exc.args[0] != errno.EIO:
                raise

    def at_login(self):
        # getty owns the tty as root until login hands it to the user.
        return self.login and os.fstat(self.fd).st_uid == 0

    def hidden_input(self):
        # Standard password prompts keep line editing but disable echo.
        # Full-screen applications and shell line editors also disable ICANON.
        flags = termios.tcgetattr(self.fd)[3]
        return (flags & (termios.ICANON | termios.ECHO)) == termios.ICANON


class LocalPanel:
    """Reserve bottom rows and paint only the strip below the console."""
    def __init__(self, console, keys, palette, config, swipe, *, mapped=False):
        self.console, self.keys = console, keys
        self.grid = tui.Grid(console.fd, palette) if palette else None
        self.mapped = mapped
        self.map_grid = self.grid
        self.selection = selection.Selection(
            lambda: not (keys.mods & {29, 56} or console.at_login() or console.hidden_input()),
            lambda: 42 in keys.mods)
        self.touch = ctl.Touch(keys, self.selection.begin, drag=self.selection.move,
                               observe=self.selection.observe, swipe=swipe)
        self.touch_fd = devices.open_event(config.touch)
        try:
            with open('/dev/fb0', 'r+b', buffering=0) as fb:
                self.display = framebuffer.Display(fb.fileno())
                self.reader = devices.TouchReader(self.touch_fd, self.touch, self.display, config)
                self.pixels = mmap.mmap(fb.fileno(), self.display.length, access=mmap.ACCESS_WRITE)
        except BaseException:
            os.close(self.touch_fd)
            raise
        keys.on_key = self.selection.record
        self.last = None
        self.repaint = 0

    def show(self):
        rows, cols = self.console.size
        # Recover a login VT left short by a prior hangup, without
        # assuming a particular screen resolution or console font.
        if self.console.login:
            font = self.grid.font if self.grid else tui.console_font(self.console.fd)[0]
            full_rows = self.display.height // len(font[0])
            if rows == self.display.rows(full_rows) and rows < full_rows:
                rows = full_rows
                self.console.size = (rows, cols)
        self.console.resize((self.display.rows(rows), cols))
        self.draw(force=True)

    def draw(self, force=False):
        # Show the selected key even where the terminal suppresses echo.
        active, preview = self.keys.active, self.touch.preview
        now = time.monotonic()
        self.selection.expire(now)
        areas = self.selection.areas if self.mapped else None
        state = (active, preview, areas, self.selection.enabled)
        if self.last != state or force or now >= self.repaint:
            # The console can erase the strip on clear or a full redraw.
            if self.console.active():
                if self.mapped:
                    if self.map_grid is None:
                        self.map_grid = tui.Grid(self.console.fd, 'green')
                    image = self.map_grid.render(active, preview, areas, self.selection.enabled)
                else:
                    image = (self.grid.render(active, preview, smart=self.selection.enabled)
                             if self.grid else layout.render(active, preview))
                self.display.paint(self.pixels, image)
                self.last = state
                self.repaint = now + 1

    def close(self):
        self.touch.cancel()
        self.keys.on_key = None
        self.selection.record(None)
        if self.map_grid:
            self.map_grid.tile.cache_clear()
        self.pixels.close()
        os.close(self.touch_fd)


class Keyboard:
    def __init__(self, console, keys, palette=None, *, mapped=False, config=None):
        self.config = config or buttons.Config()
        self.console, self.keys, self.palette = console, keys, palette
        self.mapped = mapped
        self.smart = True
        self.panel = None

    def show(self):
        if self.panel or not self.console.active():
            return
        self.panel = LocalPanel(self.console, self.keys, self.palette, self.config,
                                self.swipe, mapped=self.mapped)
        self.panel.selection.set_enabled(self.smart)
        self.panel.show()
        self.status()

    def status(self):
        label = f'TUI keyboard ({self.palette})' if self.palette else 'Built-in touch keyboard'
        suffix = ' · touch map' if self.mapped else ''
        if not self.smart:
            suffix += ' · prediction off'
        notify(f'{label} on tty{self.console.number}{suffix}')

    def swipe(self, dx):
        if dx < 0:
            self.toggle_map()
        else:
            self.toggle_prediction()

    def toggle_map(self):
        if self.panel:
            self.mapped = self.panel.mapped = not self.mapped
            self.redraw()
            self.status()

    def toggle_prediction(self):
        if self.panel:
            self.smart = not self.smart
            self.panel.touch.cancel()
            self.panel.selection.set_enabled(self.smart)
            self.redraw()
            self.status()

    def hide(self):
        if self.panel is None:
            return
        with contextlib.ExitStack() as cleanup:
            cleanup.callback(self.console.restore)
            cleanup.callback(self.keys.reset)
            cleanup.callback(self.panel.close)
            self.panel = None

    def redraw(self):
        if self.panel:
            self.panel.draw(force=True)

    def cycle_palette(self, direction):
        if not self.panel or not self.panel.grid:
            return
        names = tuple(tui.PALETTES)
        self.palette = names[(names.index(self.palette) + direction) % len(names)]
        self.panel.grid.set_palette(self.palette)
        self.redraw()
        self.status()


def run(console, owner_fd, button_fd, keys, keyboard):
    bindings = buttons.Buttons(keys, keyboard.config.bindings)
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    wanted = True
    active = True
    keyboard.show()
    while running:
        panel = keyboard.panel
        inputs = [fd for fd in (owner_fd, button_fd) if fd is not None]
        if panel:
            inputs.append(panel.touch_fd)
        ready = select.select(inputs, [], [], 0.1)[0]
        if owner_fd in ready or not running:
            break
        # While another VT or a graphical program owns the screen, release
        # held keys, suspend rendering and discard hardware button events.
        was_active, active = active, console.active()
        if not active and was_active:
            keyboard.hide()
            bindings.reset()
            keys.reset()
        if button_fd in ready:
            try:
                events = list(ctl.read_events(button_fd))
            except OSError as exc:
                # The optional device must never be the only way to recover
                # a hidden keyboard after it is unplugged.
                print(f'Button device disconnected: {exc}', file=sys.stderr)
                bindings.reset()
                keys.reset()
                button_fd = None
                wanted = True
                events = []
            for kind, code, value in events:
                if not (active and was_active):
                    continue
                if kind == ctl.EV_SYN and code == ctl.SYN_DROPPED:
                    bindings.reset()
                    keys.reset()
                    if keyboard.panel:
                        keyboard.panel.touch.cancel()
                if kind != ctl.EV_KEY:
                    continue
                action = bindings.event(code, value)
                if action == 'stop':
                    if console.at_login():
                        # The login prompt has no shell from which to restart us.
                        bindings.reset()
                        keys.reset()
                        if keyboard.panel:
                            keyboard.panel.touch.cancel()
                        wanted = True
                        continue
                    return
                if action == 'toggle':
                    wanted = not wanted
                    keyboard.hide()
                    if not wanted:
                        notify(f'Keyboard hidden on tty{console.number}.')
                elif action == 'redraw':
                    keyboard.redraw()
                elif action == 'toggle-map':
                    keyboard.toggle_map()
                elif action == 'toggle-prediction':
                    keyboard.toggle_prediction()
                elif action in ('previous-palette', 'next-palette'):
                    keyboard.cycle_palette(1 if action == 'next-palette' else -1)
        if not active:
            continue
        if wanted and keyboard.panel is None:
            keyboard.show()
        if panel and keyboard.panel is panel and panel.touch_fd in ready:
            for event in ctl.read_events(panel.touch_fd):
                if event[:2] == (ctl.EV_SYN, ctl.SYN_DROPPED):
                    keyboard.hide()
                    break
                panel.reader.event(*event)
        if keyboard.panel:
            keyboard.panel.draw()


def main(tty, session, palette='green'):
    with contextlib.ExitStack() as stack:
        # The system service follows getty, manual invocations follow a login.
        owner = None
        if session != 'login':
            owner = os.pidfd_open(int(session))
            stack.callback(os.close, owner)
        console = Console(tty, login=owner is None)
        stack.callback(os.close, console.fd)
        config = buttons.load()
        button_fd = None
        if config.device and config.bindings:
            try:
                button_fd = devices.open_event(devices.selected(config)['buttons'])
                stack.callback(os.close, button_fd)
            except (OSError, ValueError) as exc:
                print(f'Optional buttons disabled: {exc}', file=sys.stderr)
        output = ctl.Output(config.keycodes)
        stack.callback(output.close)
        keys = ctl.Keys(output.send)
        stack.callback(keys.reset)
        keyboard = Keyboard(console, keys, None if palette == 'offline' else palette,
                            mapped=palette != 'offline', config=config)
        stack.callback(keyboard.hide)
        run(console, owner, button_fd, keys, keyboard)


if __name__ == '__main__':
    main(*sys.argv[1:])
