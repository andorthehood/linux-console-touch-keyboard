"""python3 train/corpus.py data_directory > corpus.bin"""
import random
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
rng = random.Random(353)
text = []
for number in (1342, 1661, 11, 74, 120):
    raw = (root / f'book{number}.txt').read_text(encoding='utf-8-sig')
    body = re.split(r'\*\*\* START OF .*?\*\*\*', raw, maxsplit=1)[1]
    text.append(re.split(r'\*\*\* END OF ', body, maxsplit=1)[0].lower())
# Mix in modern web vocabulary and adjacent word pairs.
pairs, weights = [], []
for line in (root / 'count_2w.txt').read_text().splitlines():
    pair, count = line.split('\t')
    if re.fullmatch('[a-z]+ [a-z]+', pair):
        pairs.append(pair)
        weights.append(int(count)**0.57)
text.extend(rng.choices(pairs, weights=weights, k=50000))
words = [s.split()[0] for s in (root / 'count_1w.txt').read_text().splitlines()[:24000]]
text.extend(words)
s = ' '.join(re.findall('[a-z]+', ' '.join(text)))
sys.stdout.buffer.write(bytes(0 if ch == ' ' else ord(ch)-96 for ch in s))
