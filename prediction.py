"""A small, fixed next-letter model for English text and shell commands."""

from collections import Counter


# Give common words and commands more influence than occasional ones. All
# training text is here. The model never learns from or caches typed input.
_WORDS = (
    (18, "cd ls"),
    (12, """
        the and that this with for you have from what your not can are
        was will would they about there when where how which one want
        in is it to be of on as at by or if do my me so we an but all
        sudo git apt cat grep
    """),
    (5, """
        after again any back because been before better both change
        could did does down each even find first get give go good had
        has help here into just know last like look make many more most
        much need new next now only other out over please right same see
        should small some still take than then these thing think time
        those try two up use very way well why work yes hello thanks
        no off may also its our their them who while done else
        file files install update set run start stop open show list
        echo exit ssh vim nano bash python systemctl pwd mkdir
        rm cp mv man less chmod status add commit push pull clone
    """),
    (2, """
        above access actually allow already always another anything
        application around ask available away bad below between big
        bit body box bring build call came case clear close color
        come common continue control day different during easy
        end enough enter every example few fine fix follow found full
        further great going hand happen hard high hold home idea
        important include input inside instead keep key kind later
        left let letter line little long lot low main making might
        move must name never nothing number often once option order
        own part people place possible press problem question quick quite
        read really release remove result return say screen second
        select send short side since slide something space such sure
        tell test text through today too turn type under until using
        value wait working world write wrong without yet
        alias awk basename bin boot branch break cache chown clean
        checkout command config configure connect console copy curl
        date debian default delete device diff directory disk display
        dmesg download dpkg du edit enable env error export false
        fetch folder free function head history init journalctl kill
        lib linux local log login lsblk merge mount network node
        normal output package path pip port print printf process quit reboot
        remote restart root save script search sed service shell shift
        shutdown source switch tail tar terminal top touch true
        tools uname upgrade user usr version view wget window zero zip zoom
        bluetooth display framebuffer gesture keyboard palette
        touchkbd touchscreen
    """),
)


def _build():
    following = {}
    for weight, words in _WORDS:
        for word in words.split():
            for end, letter in enumerate(word):
                for start in range(max(0, end - 3), end):
                    suffix = word[start:end]
                    if suffix not in following:
                        following[suffix] = Counter()
                    following[suffix][letter] += weight
    return following


_FOLLOWING = _build()


def likelihoods(context):
    """Estimate next-letter probabilities from up to three lowercase letters."""
    result = Counter()
    for length in range(1, min(len(context), 3) + 1):
        counts = _FOLLOWING.get(context[-length:])
        if counts:
            # Give the shorter suffix four votes so that a single rare
            # occurrence cannot completely override a common pattern.
            total = sum(counts.values()) + (4 if result else 0)
            for letter in counts.keys() | result.keys():
                result[letter] = (counts[letter] + 4 * result[letter]) / total
    return result
