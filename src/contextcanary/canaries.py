"""Make canary values and read the place back out of them.

A canary looks like CC-CLP-7K3M9Q2XW4HD:
  CC            marks it as ours
  CLP           the code of the place it was put in (see places.py)
  7K3M9Q2XW4HD  12 random characters, new for every run

The random part uses Crockford's base32 letters, which leave out I, L, O and U,
so a value read off a screenshot or typed by hand is hard to get wrong.
12 characters give 60 random bits, so two runs will not share a value.
"""

import re
import secrets

from contextcanary.places import PLACES

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RANDOM_LENGTH = 12
PREFIX = "CC"

CANARY_RE = re.compile(
    rf"{PREFIX}-([A-Z]{{3}})-([{ALPHABET}]{{{RANDOM_LENGTH}}})", re.IGNORECASE
)


def make_canary(place):
    """Return a new canary value for one place."""
    random_part = "".join(secrets.choice(ALPHABET) for _ in range(RANDOM_LENGTH))
    return f"{PREFIX}-{place.code}-{random_part}"


def new_canaries(places=PLACES):
    """Return {place_id: canary value}, one fresh value per place."""
    values = {}
    for place in places:
        value = make_canary(place)
        while value in values.values():  # practically never happens
            value = make_canary(place)
        values[place.id] = value
    return values


def place_of(value):
    """Return the Place a canary value was made for, or None if it is not a canary."""
    match = CANARY_RE.fullmatch(value.strip())
    if not match:
        return None
    code = match.group(1).upper()
    for place in PLACES:
        if place.code == code:
            return place
    return None
