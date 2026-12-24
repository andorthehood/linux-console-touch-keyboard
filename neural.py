"""Small stateless character GRU. Missing or invalid assets leave other predictors usable."""
import ctypes as ct
from pathlib import Path
import re
from string import ascii_lowercase

_HERE = Path(__file__).resolve().parent
_FLOATS = 27 * 192 + 64 * 192 + 64 * 27 + 27
_Output = ct.c_float * 26


def _load():
    try:
        weights = (ct.c_float * _FLOATS).from_buffer_copy((_HERE / 'keyboard.gru').read_bytes())
        infer = ct.CDLL(str(_HERE / 'nextchar.so')).nextchar
        infer.argtypes = [ct.POINTER(ct.c_float), ct.c_size_t, ct.c_char_p,
                          ct.c_size_t, ct.POINTER(ct.c_float)]
        infer.restype = ct.c_int
        return weights, infer
    except (OSError, AttributeError, ValueError):
        return None


_MODEL = _load()


def suggest(text):
    if not _MODEL or not text:
        return {}
    weights, infer = _MODEL
    chars = re.sub('[^a-z]+', ' ', ' ' + text[-32:].lower())[-32:]
    data = bytes(0 if c == ' ' else ord(c) - 96 for c in chars)
    out = _Output()
    if not infer(weights, ct.sizeof(weights), data, len(data), out):
        return {}
    return dict(zip(ascii_lowercase, out))
