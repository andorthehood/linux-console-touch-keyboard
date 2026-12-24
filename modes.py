"""Stateless hints for the text immediately before a touch.

All examples are fixed. No shell is run and no paths are inspected. The caller
can mix the suggested letters with its general character distribution.
"""
import re


# The first choices get higher weight. Limit shell hints to the argument
# position where a subcommand is expected, never arbitrary file arguments.
_COMMANDS = 'apt systemctl git ls cd cat grep sudo mkdir cp mv rm nano python ssh chmod journalctl'
_SUBCOMMANDS = {
    'sudo': _COMMANDS,
    'man': _COMMANDS,
    'git': 'status add commit push pull checkout switch branch clone diff log stash show merge remote rebase restore reset fetch tag init config',
    'git remote': 'add remove set-url show rename',
    'git stash': 'pop list apply push drop show clear',
    'apt': 'update install upgrade remove search show list purge autoremove full-upgrade clean edit-sources',
    'apt-cache': 'search show policy depends',
    'systemctl': 'status restart start stop enable disable daemon-reload list-units reload cat show',
    'ip': 'address link route addr neigh rule',
    'pip': 'install list show uninstall freeze check',
    'python -m': 'pip unittest venv http.server json.tool',
    'docker': 'run build ps images compose pull exec stop start logs',
    'npm': 'install run start test init update uninstall',
    'cargo': 'run build test check fmt clippy',
}
_ALIASES = {'apt-get': 'apt', 'python3': 'python', 'pip3': 'pip'}
_SHELL = set(_SUBCOMMANDS) | _ALIASES.keys() | set(
    'ls cd pwd cp mv rm mkdir rmdir chmod chown grep sed awk ssh scp curl wget '
    'journalctl touchkbd nano vim bash sh zsh gcc g++ dpkg echo export '
    'dmesg ps tar uname'.split())
_MODULES = 'os sys time json subprocess re pathlib collections math typing functools'

_PATHS = {
    '': 'usr home etc var tmp bin dev lib opt root run sys proc boot media mnt sbin srv',
    '/usr': 'local bin share lib include sbin src',
    '/usr/local': 'bin lib share include src sbin',
    '/usr/share': 'doc man applications fonts icons',
    '/var': 'log lib cache tmp run spool',
    '/var/log': 'syslog journal apt kern.log',
    '/etc': 'systemd apt ssh hosts network default fstab profile',
    '/etc/systemd': 'system user',
    '/etc/apt': 'sources.list sources.list.d apt.conf.d',
    '/dev': 'input tty null zero fb disk serial',
    '/sys': 'class devices bus module firmware',
    '/proc': 'cpuinfo meminfo sys self',
    '~': '.local .config .cache .ssh .bashrc downloads documents',
    '~/.local': 'bin lib share state',
    '/bin': _COMMANDS, '/usr/bin': _COMMANDS,
}

_MEMBERS = {
    'os': 'path environ getcwd listdir open mkdir makedirs remove system',
    'os.path': 'join exists dirname basename abspath isfile isdir',
    'sys': 'argv exit path stdout stderr stdin',
    'subprocess': 'run popen check_output call',
}
_PHRASES = {
    'like to': 'thank know see try think use make ask',
    'i think': 'the that this they it we you',
    'would': 'like be have you',
    'could': 'you be have we',
    'thank': 'you goodness',
    'thanks': 'for again',
    'can you': 'please help tell make show',
    'could you': 'please help tell make show',
    'how are': 'you things',
    'let me': 'know see try',
    'see you': 'later soon tomorrow',
    'i want': 'to a',
    'going': 'to back',
    'at the': 'end same moment time',
    'in the': 'middle morning first next',
    'as soon': 'as',
    'on the': 'other screen left right',
}


def _line(text):
    return text[-80:].rsplit('\n', 1)[-1].lstrip().lower()


def _command(line):
    return re.split(r'&&|\|\|?|;', line)[-1].lstrip().removeprefix('$ ')


def _path(line):
    token = line.rsplit(' ', 1)[-1].rsplit('=', 1)[-1].lstrip('"\'')
    return token.replace('$home/', '~/')


def detect(text):
    """Classify the immediate context of a partial line."""
    line = _line(text)
    if not line:
        return 'english'
    token = _path(line)
    command = _command(line)
    head = command.partition(' ')[0]
    if token.startswith(('/', './', '../', '~/')) or (
            '/' in token and '://' not in token and
            (head in _SHELL or token.startswith(('src/', 'lib/', 'bin/', 'etc/', 'var/')))):
        return 'path'
    if (head in _SHELL or line.startswith(('$ ', '#!', 'if [', 'while [')) or
            re.match(r'(?:for|while|if)\b.*;', line) or
            re.match(r'\w+\s+--?[a-z]', command)):
        return 'shell'
    words = line.split()
    if words[0] == 'from' and len(words) >= 2:
        if words[1] in _MODULES.split() or (len(words) >= 3 and
                len(words[2]) >= 2 and 'import'.startswith(words[2])):
            return 'code'
    if (re.match(r'(?:def|class|import|return|int|void|const|unsigned|static|char)\s|'
                 r'#(?:inc|def|if)|for \w+ in\b|for [ijkx] i?$', line) or
            re.search(r'\w+\(|(?:^|\s)(?:os|sys|subprocess|self)\.|'
                      r'==|!=|->|\s=\s|[{}]|(?:^|\s)(?:if|while|for)\s*\(', line)):
        return 'code'
    return 'english'


def _next(words, prefix):
    scores = {}
    for i, word in enumerate(words.split()):
        if word.startswith(prefix) and len(word) > len(prefix):
            char = word[len(prefix)]
            if 'a' <= char <= 'z':
                scores[char] = scores.get(char, 0) + (4 if i == 0 else 2 if i == 1 else 1)
    total = sum(scores.values())
    return {c: score / total for c, score in scores.items()}


def _shell(line):
    if re.match(r'if\b.*;\s*\w*$', line):
        return _next('then', line.rpartition(';')[2].strip())
    if re.match(r'(?:for|while)\b.*;\s*\w*$', line):
        return _next('do', line.rpartition(';')[2].strip())
    command = _command(line)
    before, _, prefix = command.rpartition(' ')
    args = before.split()
    if not args:
        return _next(_COMMANDS, prefix) if line.startswith('$ ') else {}
    if args[0] == 'sudo' and len(args) > 1:
        args.pop(0)
    args[0] = _ALIASES.get(args[0], args[0])
    return _next(_SUBCOMMANDS.get(' '.join(args), ''), prefix)


def _code(before, prefix):
    if before.endswith('#'):
        return _next('include define ifdef ifndef endif', prefix)
    if before.endswith('#include <'):
        return _next('stdio.h stdlib.h stdint.h string.h math.h unistd.h', prefix)
    if before.endswith('.'):
        owner = re.search(r'([a-z.]+)\.$', before)
        return _next(_MEMBERS.get(owner[1], ''), prefix) if owner else {}
    before = before.strip()
    if re.fullmatch(r'from [\w.]+', before):
        return _next('import', prefix)
    if re.fullmatch(r'for \w+', before):
        return _next('in', prefix)
    choices = {
        'import': _MODULES,
        'int': 'main', 'void': 'main', 'const': 'char int unsigned',
        'unsigned': 'int char long short', 'static': 'void int const',
        'return': 'true false none null',
    }
    return _next(choices.get(before, ''), prefix)


def suggest(text, mode):
    """Return conditional letter weights summing to one, or {} to abstain."""
    line = _line(text)
    if mode == 'path':
        parent, slash, prefix = _path(line).rpartition('/')
        return _next(_PATHS.get(parent, ''), prefix) if slash else {}
    if mode == 'shell':
        return _shell(line)
    match = re.search('[a-z]*$', line)
    before, prefix = line[:match.start()], match[0]
    if mode == 'code':
        return _code(before, prefix)
    if mode == 'english' and prefix and before.endswith(' '):
        words = before.split()
        for size in (2, 1):
            phrase = ' '.join(words[-size:])
            if phrase in _PHRASES:
                return _next(_PHRASES[phrase], prefix)
    return {}
