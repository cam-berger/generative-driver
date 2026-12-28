"""What a worker is given to read, for the tests of the one driver format and of the package of data.

The interface model is the one statement of a driver, in one format, and workers get one document for it
(docs/adr/0010-a-package-is-data-in-one-format.md, decision 3). A package holds data and no code
(the package-format Run, Behaviour 03-B16, in `.scratch/resolved.md`). This file names that document and the words
no text a worker gets may still hold.
"""
import re
from pathlib import Path

# An earlier format tag, talk of schemas 3 to 6, or a contract: one a worker writes, a tool it writes one with, or
# the file a package of an earlier format held.
EARLIER = re.compile(r'interface-model/[3-6]|[Ss]chemas?[ -][3-6]\b|contract\.json|CONTRACT\.md|contract\.py')
# What a package of an earlier format held or did: its reference, its own command line, the tool that ran that
# command line, the flag for its own copy of the runtime, and its other files.
GONE = re.compile(r"REFERENCE\.md|package reference|python -m driver|package's (?:own )?command line|package_execute"
                  r'|runtime_current|mcp-tools\.json|protocol\.json|manifest\.sha256|driver/model\.json'
                  r'|driver/__main__')
# The interpretation path that wrote a static description and no driver: its skill, its three tools and its format
# (the static-path-removal Run, Behaviour 01-B6, in `.scratch/resolved.md`).
STATIC = re.compile(r'interpret-firmware-binary|firmware_(?:prepare|collect|validate)|interface-model/2\b'
                    r'|[Ss]chema[ -]2\b')
# What BRIEF.md of each front end asks of the worker's model.
ASK = ('In `model.json`, write a `description` of each operation, parameter and output, the `unit` of each number, and '
       'an uncertainty where the evidence leaves a meaning open.')
# What every text says that a worker interprets a firmware by: the owner's words on the firmware's own names, and that
# the code has the last word (run-faults ticket 07, in `.scratch/resolved.md`).
NAMES = ('Names, help texts and log messages in the firmware say what its operations mean, so use them as evidence. '
         'Where the firmware stores them encoded and decodes them itself when it runs, decoding them is part of this '
         'analysis. A name is evidence, not proof: what the code does decides.')
# Passwords that are not said to be an evaluator's. A ban on reading them can be taken for a ban on whatever the
# firmware keeps out of plain sight.
OWNERLESS = re.compile(r'(?<!evaluator )passwords?', re.IGNORECASE)


def model_document():
    """The path of the tool's one model document."""
    from generative_driver.toolkit import resources_root
    return resources_root() / 'docs' / 'INTERFACE_MODEL.md'


def texts_of(folder):
    """Every file under `folder` that is UTF-8 text, by its relative name."""
    texts = {}
    for path in sorted(Path(folder).rglob('*')):
        if path.is_file():
            try:
                texts[path.relative_to(folder).as_posix()] = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                pass
    return texts


def earlier_names(texts):
    """Each (name, words) of `texts`, {name: text}, where a text still names an earlier format or a worker's contract."""
    return sorted((name, found) for name, text in texts.items() for found in EARLIER.findall(text))


def one_line(text):
    """`text` with each line break and run of blanks as one blank, so that words a line break divides are found."""
    return ' '.join(text.split())


def ownerless_passwords(texts):
    """The name of each of `texts`, {name: text}, that speaks of passwords without saying that they are an
    evaluator's."""
    return sorted(name for name, text in texts.items() if OWNERLESS.search(one_line(text)))


def gone_names(texts):
    """Each (name, words) of `texts`, {name: text}, where a text still names what a package no longer holds or does."""
    return sorted((name, found) for name, text in texts.items() for found in GONE.findall(one_line(text)))
