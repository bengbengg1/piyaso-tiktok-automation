"""Standardize app mentions while retaining everyday Turkish expressions."""
import re

_NAME = re.compile(r"\bpiyaso\b(?!\s+(?:yap\w*|biraz\b|dediğiniz\b|nerede\b|nerde\b))", re.I)


def correct(text):
    return _NAME.sub(lambda m: 'PİYASOO' if m.group().isupper() else 'Piyasoo', text)
