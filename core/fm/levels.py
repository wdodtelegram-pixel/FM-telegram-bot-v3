"""Pull a floor out of a free-text location ("Level 3 Plant Room", "Podium Level 1", "Roof", "Basement Plant Room")."""

import re

_NUMBERED = re.compile(r'\b(?:level|lvl|floor|storey|story|l)\s*-?\s*(\d{1,2})\b|\b(\d{1,2})\s*/?\s*f\b|\b(\d{1,2})(?:st|nd|rd|th)\s+(?:floor|storey|level)\b', re.I)
_BASEMENT = re.compile(r'\b(?:basement|b\s*-?\d?)\b', re.I)
_NAMED = (('gnd', 'Ground', re.compile(r'\b(?:ground|g/f|gf)\b', re.I)),
          ('roof', 'Roof', re.compile(r'\broof(?:top)?\b', re.I)),
          ('pod', 'Podium', re.compile(r'\bpodium\b', re.I)))

OTHER = ('oth', 'Other')

FILTER_LEVELS = (1, 2, 3, 4, 5, 6)      # the levels the Telegram filter offers, always all six


def level_of(location):
    """(code, label) for a location. The code is short and safe inside Telegram button data."""
    text = (location or '').strip()
    if not text:
        return OTHER
    m = _NUMBERED.search(text)
    if m:
        n = int(next(g for g in m.groups() if g))
        return f'l{n}', f'Level {n}'
    if _BASEMENT.search(text):
        return 'bsm', 'Basement'
    for code, label, pattern in _NAMED:
        if pattern.search(text):
            return code, label
    return OTHER


def sort_key(code):
    """Basement, Ground, Level 1..n, Podium, Roof, Other."""
    if code == 'bsm':
        return (0, 0)
    if code == 'gnd':
        return (1, 0)
    if code.startswith('l') and code[1:].isdigit():
        return (2, int(code[1:]))
    return {'pod': (3, 0), 'roof': (4, 0)}.get(code, (5, 0))
