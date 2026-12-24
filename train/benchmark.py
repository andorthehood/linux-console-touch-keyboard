"""Small fixed diagnostic, only inside-word letters, no typed text or devices."""
import math
from pathlib import Path
import re
import statistics
import sys
import time

sys.path.append(str(Path(__file__).resolve().parents[1]))
import language
import layout
import prediction
import selection

samples={
 'English':"""please open the file and let me know when it is done
i would like to make this keyboard easier to use with my thumbs
the green color looks great and i can see the letters clearly
sometimes my fingers land between two keys while i am typing
could you change the size of the buttons on the screen""",
 'shell':"""sudo apt update
git status
git checkout main
python -m unittest
systemctl restart touchkbd
ls -la /usr/local/lib
grep -i error /var/log/syslog
journalctl -b
mkdir projects
cd projects""",
 'uncommon':"""yesterday a curious squirrel scrambled across the garden fence
violet clouds drifted slowly past the mountains
a musician dropped a silver trumpet beside a bicycle"""}

codes = {char: key for key, char in selection.LETTERS.items()}


def mass(areas, key):
    """Integrate a hypothetical centered Gaussian finger with 13x12 px std dev."""
    def cdf(x):
        return 0.5 * (1 + math.erf(x / math.sqrt(2)))
    cx, top = layout._key_position(key)
    cy = top + 20
    result = 0
    for i, (bottom, keys) in enumerate(areas.columns):
        if key in keys:
            j = keys.index(key)
            left, right = areas.cuts[i:i+2]
            low, high = bottom[j-1:j+1]
            result += ((cdf((right-cx)/13) - cdf((left-cx)/13))
                       * (cdf((high-cy)/12) - cdf((low-cy)/12)))
    return result


def compare(sentences):
    stats = {'old': [], 'new': []}
    durations = []
    for line in sentences.splitlines():
        for i, letter in enumerate(line):
            if not (i and line[i-1].isalpha() and letter.isalpha()):
                continue
            prefix = line[:i]
            old = prediction.likelihoods(re.search('[a-z]+$', prefix)[0][-3:])
            start = time.perf_counter_ns()
            new = language.suggest(prefix)
            durations.append((time.perf_counter_ns() - start) / 1e6)
            for tag, weights in (('old', old), ('new', new)):
                best = max(weights.values(), default=0)
                correct = weights.get(letter, 0) == best and best > 0
                simulated = mass(selection.Areas(weights), codes[letter])
                stats[tag].append((int(correct), simulated))
    for tag, results in stats.items():
        first, touch = zip(*results)
        print(f'{tag} top guess {sum(first)}/{len(first)} ({statistics.mean(first):.1%}), '
              f'simulated tap {statistics.mean(touch):.2%}')
    print(f'Prediction median {statistics.median(durations):.2f} ms, '
          f'p95 {sorted(durations)[int(.95 * len(durations))]:.2f} ms')


if __name__ == '__main__':
    for group, sentences in samples.items():
        print(group)
        compare(sentences)
