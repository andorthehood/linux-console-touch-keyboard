"""Combine character predictions, indexed word counts and sparse context hints."""
from collections import Counter
import re

import lexicon
import modes
import neural
import prediction

WINDOW = 48


def suggest(text, mode=None):
    """Estimate the next letter given a short, transient window of typed text."""
    text = text[-WINDOW:].lower()
    if not text:
        return {}
    mode = mode or modes.detect(text)
    hint = modes.suggest(text, mode)
    prefix = re.search('[a-z]*$', text)[0]
    # Avoid applying generic English word completions to short options or digits.
    if not prefix and not hint and not text.endswith(' '):
        return {}
    recurrent = neural.suggest(text)
    words = lexicon.suggest(text)
    small = prediction.likelihoods(prefix[-3:])
    if mode == 'english':
        sources = [(words, 0.46), (recurrent, 0.34), (small, 0.20)]
    else:
        sources = [(words, 0.25), (recurrent, 0.30), (small, 0.45)]
    if hint:
        # Specific command, path or phrase hints get priority over general prose.
        sources.append((hint, 1.8))
    result = Counter()
    for scores, weight in sources:
        for letter, chance in scores.items():
            result[letter] += weight * chance
    total = sum(result.values())
    if not total:
        return {}
    return {c: p / total for c, p in result.items()}
