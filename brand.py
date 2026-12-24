"""Correct legacy Turkish copy without changing technical IDs or existing Piyasoo mentions."""
import re

_ACTIVITY = re.compile(r"\bpiyaso(ya|su|nun)\b|\bpiyaso\b(?=\s+(?:yap\w*|biraz|dediğiniz|nerede|nerde)\b)", re.I)
_NAME = re.compile(r"\bpiyaso\b", re.I)


def correct(text):
    def activity(match):
        suffix = (match[1] or '').lower()
        word = 'piyasa' + {'': '', 'ya': 'ya', 'su': 'sı', 'nun': 'nın'}[suffix]
        if match[0].isupper():
            return word.replace('i', 'İ').upper()
        return word.capitalize() if not text[:match.start()].strip() else word

    return _NAME.sub('Piyasoo', _ACTIVITY.sub(activity, text))
