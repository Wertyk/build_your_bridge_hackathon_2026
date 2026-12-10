"""Normalize supplier names for registry lookup, scoring, and display diffs."""

import re
from unicodedata import category, normalize

# The longer Vietnamese forms precede their shorter variants.
_LEGAL_PREFIXES = tuple(
    form.split()
    for form in (
        "CONG TY TNHH HAI THANH VIEN TRO LEN",
        "CONG TY TNHH MOT THANH VIEN",
        "CONG TY TNHH MTV",
        "CONG TY TNHH",
        "CONG TY TRACH NHIEM HUU HAN",
        "CONG TY CO PHAN",
        "CONG TY HOP DANH",
        "CONG TY CP",
        "DOANH NGHIEP TU NHAN",
        "CTY TNHH MTV",
        "CTY TNHH",
        "CTY CP",
        "CTCP",
        "DNTN",
    )
)
_LEGAL_SUFFIXES = frozenset(
    {
        "CO",
        "LTD",
        "JSC",
        "CORP",
        "INC",
        "LLC",
        "LLP",
        "PLC",
        "COMPANY",
        "LIMITED",
        "CORPORATION",
        "INCORPORATED",
    }
)
_LETTER_REPLACEMENTS = str.maketrans({"Đ": "D", "đ": "d"})


def normalize_name(name: str) -> str:
    """Fold accents and case, split punctuation, and strip boundary legal forms."""
    decomposed = normalize("NFKD", name.translate(_LETTER_REPLACEMENTS))
    unaccented = "".join(char for char in decomposed if not category(char).startswith("M"))
    tokens = "".join(char if char.isalnum() else " " for char in unaccented.upper()).split()

    for prefix in _LEGAL_PREFIXES:
        if tokens[: len(prefix)] == prefix:
            tokens = tokens[len(prefix) :]
            break
    while tokens and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()

    # Treat both spellings of the Filipino surname particle alike.
    return re.sub(r"\bDE LA\b", "DELA", " ".join(tokens))
