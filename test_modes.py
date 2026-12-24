"""Fixture-only tests for mode detection and sparse language hints."""
from pathlib import Path
import sys
import unittest

sys.path.append(str(Path(__file__).resolve().parent))
import modes


class ModeTests(unittest.TestCase):
    def check_hints(self, mode, cases):
        for text, letter in cases.items():
            with self.subTest(text=text):
                self.assertEqual(modes.detect(text), mode)
                result = modes.suggest(text, mode)
                self.assertAlmostEqual(sum(result.values()), 1)
                self.assertTrue(all('a' <= c <= 'z' and len(c) == 1 and p > 0
                                    for c, p in result.items()))
                self.assertEqual(max(result, key=result.get), letter)

    def test_phrase_prefix(self):
        self.check_hints('english', {
            'I would like to th': 'a', 'I think th': 'e',
            'Thanks f': 'o', 'Could  you pl': 'e',
            'let me kn': 'o', 'as soon a': 's',
        })

    def test_commands(self):
        self.check_hints('shell', {
            'git st': 'a', 'git sta': 't', 'sudo a': 'p',
            'sudo apt ins': 't', 'sudo apt-get upd': 'a', 'git remote ad': 'd',
            'python3 -m pi': 'p', '$ systemctl res': 't',
            'cd src && git co': 'm', 'if [ -f file ]; th': 'e',
            'for item in files; d': 'o',
        })

    def test_paths(self):
        self.check_hints('path', {
            '/usr/lo': 'c', 'cd /va': 'r', 'ls -l /var/lo': 'g',
            'nano ~/.co': 'n', 'cat "/etc/sy': 's', 'cd $HOME/.loc': 'a',
            'cd /usr/local/bi': 'n',
        })
        for text in ('./unknown', '../foo', 'cd /some/unknown', '/home/name'):
            self.assertEqual(modes.detect(text), 'path')
            self.assertEqual(modes.suggest(text, 'path'), {})

    def test_programming(self):
        self.check_hints('code', {
            'import s': 'y', 'from pathlib im': 'p', 'sys.arg': 'v',
            'os.path.j': 'o', 'subprocess.ru': 'n', 'for i i': 'n',
            '#inc': 'l', '#include <std': 'i', 'int ma': 'i', 'const ch': 'a',
        })

    def test_abstain(self):
        for text in ('', ' ', 'from the image', 'is this a test', 'and/or',
                     'an unknown phrase th', 'from the i', 'for a while'):
            self.assertEqual(modes.detect(text), 'english')
            self.assertEqual(modes.suggest(text, 'english'), {})
        for text in ('git status', 'sudo apt install pack', 'git custom', 'git --',
                     'self.unknown', 'def example(x):', 'int count = 42'):
            self.assertEqual(modes.suggest(text, modes.detect(text)), {})

    def test_current_line_only(self):
        self.check_hints('english', {'sudo apt install\nI think th': 'e'})
        self.check_hints('path', {'hello ' * 60 + 'cd /usr/sh': 'a'})
        self.assertEqual(modes.detect('cat /proc/cpuinfo\n'), 'english')


if __name__ == '__main__':
    unittest.main()
