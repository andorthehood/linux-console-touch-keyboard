"""Build the offline word index from Peter Norvig's public frequency lists.

Source: https://norvig.com/ngrams/ (count_1w.txt and count_2w.txt).
Run from the touchkbd source directory with both files in DATA_DIR:
    python3 -B train/build_lexicon.py DATA_DIR
"""
import argparse
import array
import collections
import itertools
from pathlib import Path
import struct
import sys
import zlib


def frequencies(path):
    with path.open('rb') as src:
        for line in src:
            text, weight = line.rstrip().split(b'\t')
            yield text.lower(), int(weight)


def packed(kind, numbers):
    data = array.array(kind, numbers)
    if sys.byteorder != 'little':
        data.byteswap()
    return data.tobytes()


def cumulative(weights):
    # Even the rarest pair occurs 100,000 times. Scaling keeps the
    # cumulative counts in 32 bits with ample resolution for prediction.
    units = (max(1, round(weight / 4096)) for weight in weights)
    return packed('I', itertools.accumulate(units, initial=0))


def build(directory):
    counts = {}
    for word, weight in frequencies(directory / 'count_1w.txt'):
        if word.isalpha():
            counts[word] = weight
        if len(counts) == 50000:
            break
    words = sorted(counts)
    ids = {word: i for i, word in enumerate(words)}
    by_prev = collections.defaultdict(collections.Counter)
    for text, weight in frequencies(directory / 'count_2w.txt'):
        first, second = text.split()
        if first in ids and second in ids:
            by_prev[ids[first]][ids[second]] += weight

    starts = [0]
    next_ids = array.array('H')
    pair_weights = []
    for i in range(len(words)):
        for idx, weight in sorted(by_prev.get(i, {}).items()):
            next_ids.append(idx)
            pair_weights.append(weight)
        starts.append(len(next_ids))
    payload = b''.join((
        struct.pack('<II', len(words), len(next_ids)),
        cumulative(counts[word] for word in words),
        packed('I', starts),
        cumulative(pair_weights),
        packed('H', next_ids),
        b'\n'.join(words),
    ))
    data = b'RGLEX01\n' + zlib.compress(payload, 9)
    if len(data) > 2 * 1024**2 or len(payload) > 3 * 1024**2:
        raise ValueError('Index exceeds runtime limits')
    print(f'{len(words)} words, {len(next_ids)} pairs, {len(data):,} bytes')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    (Path(__file__).resolve().parents[1] / 'words.dat').write_bytes(build(args.directory))
