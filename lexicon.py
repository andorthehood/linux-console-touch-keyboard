"""Stateless next-letter probabilities from a compact word and word-pair index."""
from bisect import bisect_left, bisect_right
from pathlib import Path
import re
import struct
import sys
import zlib


_TAIL = re.compile(rb'(?:([a-z]+)[ \t]+)?([a-z]*)\Z')


def _load(path):
    """Keep only the sorted words and packed numeric arrays in memory."""
    try:
        with path.open('rb') as src:
            if src.read(8) != b'RGLEX01\n':
                return None
            data = src.read(2 * 1024**2 + 1)
        if len(data) > 2 * 1024**2 or sys.byteorder != 'little':
            return None
        stream = zlib.decompressobj()
        raw = memoryview(stream.decompress(data, 3 * 1024**2))
        if not stream.eof or stream.unused_data:
            return None
        n, m = struct.unpack_from('<II', raw)
        if not 0 < n <= 65535 or not 0 < m <= 400000:
            return None
        # See train/build_lexicon.py for layout and frequency scaling.
        a = 8 + 4*(n + 1)
        b = a + 4*(n + 1)
        c = b + 4*(m + 1)
        d = c + 2*m
        counts = raw[8:a].cast('I')
        starts = raw[a:b].cast('I')
        pair_counts = raw[b:c].cast('I')
        next_ids = raw[c:d].cast('H')
        words = raw[d:].tobytes().split(b'\n')
        if len(words) != n or len(next_ids) != m or starts[0] != 0 or starts[-1] != m:
            return None
        return words, counts, starts, pair_counts, next_ids
    except (OSError, ValueError, TypeError, IndexError, struct.error, zlib.error):
        return None


_INDEX = _load(Path(__file__).resolve().with_name('words.dat'))


def suggest(text):
    """Predict a-z after a word prefix, using its preceding word when known."""
    if _INDEX is None:
        return {}
    words, counts, starts, pairs, ids = _INDEX
    # Each call uses only its argument. Unknown characters split tokens.
    tail = text[-80:].lower().encode('ascii', 'replace')
    previous, prefix = _TAIL.search(tail).groups()
    if not prefix and tail and tail[-1:] not in (b' ', b'\t'):
        return {}
    lo = bisect_right(words, prefix)  # Skip a complete word with no next letter.
    hi = bisect_left(words, prefix + b'{', lo)
    if lo == hi:
        return {}
    first = last = 0
    if previous:
        i = bisect_left(words, previous)
        if i < len(words) and words[i] == previous:
            start, end = starts[i], starts[i+1]
            if 0 <= start <= end <= len(ids):
                first = bisect_left(ids, lo, start, end)
                last = bisect_left(ids, hi, first, end)

    # The word list and each pair list share the same sort order. Subtract
    # cumulative counts at letter boundaries instead of visiting each word.
    total = counts[hi] - counts[lo]
    matches = pairs[last] - pairs[first]
    if total <= 0 or matches < 0:
        return {}
    # Soften sparse pairs with about one million counts of unigram evidence.
    pair_scale = 0.8 / (matches + 256)
    word_scale = (1 - matches * pair_scale) / total
    result = {}
    while lo < hi:
        if len(words[lo]) <= len(prefix):
            return {}
        letter = words[lo][len(prefix)]
        if not 97 <= letter <= 122:
            return {}
        stop = bisect_left(words, prefix + bytes((letter + 1,)), lo + 1, hi)
        split = bisect_left(ids, stop, first, last) if first < last else last
        result[chr(letter)] = ((counts[stop] - counts[lo]) * word_scale +
                               (pairs[split] - pairs[first]) * pair_scale)
        lo, first = stop, split
    return result
