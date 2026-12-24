"""Optional input settings and hardware button bindings for the keyboard."""
from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib


DEFAULT_PATH = '/etc/touchkbd.toml'
ACTIONS = frozenset(('toggle', 'redraw', 'stop', 'toggle-map', 'toggle-prediction',
                     'next-palette', 'previous-palette'))
KEY_MAX = 0x2ff


@dataclass
class Config:
    touch: str = 'auto'
    device: str | None = None
    bindings: dict[tuple[int, ...], str | int] = field(default_factory=dict)
    swap_xy: bool = False
    invert_x: bool = False
    invert_y: bool = False

    @property
    def keycodes(self):
        return {target for target in self.bindings.values() if type(target) is int}


def _table(data, name, fields):
    if not isinstance(data, dict):
        raise ValueError(f'{name} must be a TOML table')
    unknown = data.keys() - fields
    if unknown:
        raise ValueError(f'unknown setting in {name}: {min(unknown)}')
    return data


def _device(value, section):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f'{section}.device must be a nonempty string')
    if value.startswith('/') and (not value.startswith('/dev/input/')
                                  or '..' in Path(value).parts
                                  or len(Path(value).parts) < 4):
        raise ValueError(f'{section}.device path must be under /dev/input/')
    return value


def _parse(data):
    _table(data, 'configuration', {'touch', 'buttons'})
    touch = _table(data.get('touch', {}), '[touch]', {'device', 'swap_xy', 'invert_x', 'invert_y'})
    buttons = _table(data.get('buttons', {}), '[buttons]', {'device', 'bindings'})
    cfg = Config(touch=_device(touch.get('device', 'auto'), 'touch'))
    for field_name in ('swap_xy', 'invert_x', 'invert_y'):
        setting = touch.get(field_name, False)
        if type(setting) is not bool:
            raise ValueError(f'touch.{field_name} must be true or false')
        setattr(cfg, field_name, setting)
    if 'device' in buttons:
        cfg.device = _device(buttons['device'], 'buttons')
        if cfg.device == 'auto':
            raise ValueError('buttons.device needs a path or exact name. "auto" selects a touchscreen.')
    bindings = buttons.get('bindings', {})
    if not isinstance(bindings, dict):
        raise ValueError('[buttons.bindings] must be a TOML table')
    if bindings and not cfg.device:
        raise ValueError('set buttons.device before defining button bindings')
    for source, target in bindings.items():
        if not re.fullmatch(r'[0-9]{1,3}(?:\+[0-9]{1,3})?', source):
            raise ValueError(f'invalid binding {source!r}, expected "115" or "114+115"')
        codes = tuple(sorted(int(code) for code in source.split('+')))
        if len(set(codes)) != len(codes) or not (1 <= codes[0] <= codes[-1] <= KEY_MAX):
            raise ValueError(f'binding {source!r} needs distinct EV_KEY codes from 1 to {KEY_MAX}')
        if codes in cfg.bindings:
            raise ValueError(f'duplicate binding for {source!r}')
        if type(target) is int:
            if not 1 <= target <= KEY_MAX:
                raise ValueError(f'keycode for {source!r} must be from 1 to {KEY_MAX}')
        elif not isinstance(target, str) or target not in ACTIONS:
            choices = ', '.join(sorted(ACTIONS))
            raise ValueError(f'expected an integer keycode or one of {choices} for {source!r}')
        cfg.bindings[codes] = target
    return cfg


def load(path=DEFAULT_PATH):
    """A missing configuration leaves the keyboard fully usable by touch."""
    try:
        with Path(path).open('rb') as src:
            return _parse(tomllib.load(src))
    except FileNotFoundError:
        return Config()
    except (OSError, ValueError) as error:
        raise ValueError(f'{path}: {error}') from error


class Buttons:
    """Dispatch single presses and unordered two-button chords."""
    def __init__(self, keys, bindings):
        self.keys = keys
        self.bindings = {tuple(sorted(codes)): target for codes, target in bindings.items()}
        self.chord_keys = {c for pair in self.bindings if len(pair) == 2 for c in pair}
        self.down = set()
        self.pending = set()
        self.held = set()

    def _emit(self, codes, *, tap=False):
        target = self.bindings.get(codes)
        if isinstance(target, int):
            source = ('button', *codes)
            self.keys.press(source, target)
            if tap:
                self.keys.release(source)
            else:
                self.held.add(codes)
        else:
            return target

    def event(self, code, value):
        # Ignore the source device's repeats. The virtual keyboard repeats
        # held keys itself, while named actions should run only once.
        if value == 1 and code not in self.down:
            if code not in self.chord_keys and (code,) not in self.bindings:
                return None
            self.down.add(code)
            if code not in self.chord_keys:
                return self._emit((code,))
            for other in sorted(self.down - {code}):
                pair = tuple(sorted((code, other)))
                if pair in self.bindings:
                    self.pending.discard(other)
                    return self._emit(pair)
            self.pending.add(code)
        elif value == 0 and code in self.down:
            self.down.remove(code)
            for codes in list(self.held):
                if code in codes:
                    self.held.remove(codes)
                    self.keys.release(('button', *codes))
            if code in self.pending:
                self.pending.remove(code)
                return self._emit((code,), tap=True)

    def reset(self):
        """Cancel pending actions and release only this device's held keys."""
        self.down.clear()
        self.pending.clear()
        for codes in self.held:
            self.keys.release(('button', *codes))
        self.held.clear()
