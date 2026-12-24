# Next-letter prediction for the Linux console touch keyboard

The service predicts the next letter after a key is released. It uses
a short context from the current keyboard session. The predictor never
trains on typed text. The separate touch calibration uses only aggregate
offsets. No system-wide ML package is needed at runtime.

## Components

- A 64-unit character GRU processes up to 32 lowercase letters and spaces.
  It has 19,227 floating-point parameters, stored in the 76,908-byte
  `keyboard.gru`. The native helper `nextchar.so` links to libc and
  libm. It calculates the distribution over the 26 letters at each call.
- `words.dat` holds 50,000 words and 248,574 word pairs. The prefix lookup
  uses the preceding word when it has a matching entry.
- `language.py` combines these distributions with the small original
  vocabulary in `prediction.py` and heuristics in `modes.py`. The latter
  recognize common command arguments, paths, code constructs and a few
  phrases. For example, the difference between “I would like to th” and
  “I think th” uses explicit phrase hints. The GRU alone favors E in
  both examples.
- Missing model assets leave the remaining predictors usable. Turning prediction off
  disables adjustment and clears the working context and touch calibration.

## Training inputs

The five book texts come from Project Gutenberg. See
[Pride and Prejudice](https://www.gutenberg.org/ebooks/1342),
[The Adventures of Sherlock Holmes](https://www.gutenberg.org/ebooks/1661),
[Alice's Adventures in Wonderland](https://www.gutenberg.org/ebooks/11),
[The Adventures of Tom Sawyer](https://www.gutenberg.org/ebooks/74) and
[Treasure Island](https://www.gutenberg.org/ebooks/120).

The word and adjacent-word frequency lists come from Peter Norvig's
[Natural Language Corpus Data](https://www.norvig.com/ngrams/), derived
from Google's Web Trillion Word Corpus. These lists also supply examples
of modern vocabulary to the trainer. The raw training files are temporary.
Checksums in `sources.sha256` identify the versions used on this device.

## Rebuilding

For a normal build, run `./build-model` from the repository root. The
trained weights are included. The following steps are only for retraining.

Run from the repository root on little-endian Linux. Training needs
a C compiler, OpenBLAS with CBLAS and Python 3. The commands below rebuild
the user copy. The root-owned service uses a separate copy. Compile the shared
library for the architecture of the target device.

```bash
set -eu
repo=$PWD
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
for book in 1342 1661 11 74 120; do
    curl -fsSL "https://www.gutenberg.org/cache/epub/$book/pg$book.txt" -o "$work/book$book.txt"
done
for name in count_1w count_2w; do
    curl -fsSL "https://www.norvig.com/ngrams/$name.txt" -o "$work/$name.txt"
done
(cd "$work" && sha256sum -c "$repo/train/sources.sha256")
python3 -B train/corpus.py "$work" > "$work/corpus.bin"
python3 -B train/build_lexicon.py "$work"
cc -O3 -ffast-math train/fit.c -lopenblas -lm -o "$work/fit"
OPENBLAS_NUM_THREADS=1 nice -n 12 "$work/fit" "$work/corpus.bin" keyboard.gru 3600
cc -O3 -fno-math-errno -fPIC -shared -Wl,-z,relro,-z,now -fstack-protector-strong train/infer.c -o nextchar.so -lm
python3 -IB train/benchmark.py
./touchkbd check
```

The original fit used 3,600 batches of 48 random 32-character windows
from a 2,863,956-character corpus. Floating-point results may vary
with compiler and BLAS versions. The trainer prints training loss every
100 steps. Run `sha256sum -c train/model.sha256` after a normal build to
check the bundled weights and generated word index.

## On-device check

The fixed examples in `benchmark.py` compare the former three-letter
model with the combined predictor. They only score letters that follow
another letter. Ties for the highest score count as correct. Examples
can overlap vocabulary and command hints. This is a small regression
check with no claim of general accuracy.

| Sample | Prior top guess | New top guess |
| --- | ---: | ---: |
| English | 94/177 | 124/177 |
| Shell | 66/116 | 84/116 |
| Less common words | 21/114 | 66/114 |

The simulated tap statistic integrates a hypothetical centered Gaussian
touch distribution over the map, with standard deviations of 13 and 12
pixels. Actual typing accuracy depends on the user. Timings cover letter
prediction only, excluding map generation and display updates.
