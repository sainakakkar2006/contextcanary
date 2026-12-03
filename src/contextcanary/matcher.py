"""Find canary values inside request and response bodies.

An app does not always send text as it read it. It may encode it, hash it or
compress it first. For every canary the matcher builds the shapes it could take
and searches every decompressed layer of the body (see unpack.py) for them.

Shapes it looks for (the "form" in a Match):
  plain       the value itself, any upper or lower case
  url-encoded the value after undoing %XX escapes
  json-escaped  the value after undoing \\u00XX escapes
  base64, base64url   the value base64-encoded, at any byte position
  hex         the value as hex digits
  md5, sha1, sha256   a hex hash of the value

The idea of checking encoded and hashed forms comes from Leaky Forms
(Senol et al., USENIX Security 2022), which found emails leaking from web
forms in the same kinds of shapes.
"""

import base64
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import unquote_to_bytes

from contextcanary.unpack import unpack

HASHES = ("md5", "sha1", "sha256")
JSON_ESCAPE_RE = re.compile(rb"\\u00([0-9a-fA-F]{2})")


@dataclass(frozen=True, order=True)
class Match:
    place: str
    value: str
    form: str
    layer: str  # "raw", "gzip", "gzip+gzip" and so on


def base64_needles(data, urlsafe=False):
    """Return the base64 text of data as it would look at any byte offset.

    Base64 turns every 3 bytes into 4 characters, so the same value encodes
    differently depending on where it starts inside a longer message. For each
    of the 3 possible offsets we keep only the characters that depend on the
    value alone, not on the bytes around it.
    """
    encode = base64.urlsafe_b64encode if urlsafe else base64.b64encode
    needles = []
    for offset in range(3):
        encoded = encode(b"\0" * offset + data).rstrip(b"=")
        skip = (0, 2, 3)[offset]  # characters mixed with the bytes before
        cut = 1 if (offset + len(data)) % 3 else 0  # last character mixed with the bytes after
        needles.append(encoded[skip:len(encoded) - cut])
    return needles


def _json_unescape(data):
    return JSON_ESCAPE_RE.sub(lambda m: bytes([int(m.group(1), 16)]), data)


class Matcher:
    """Searches bodies for the canaries of one run."""

    def __init__(self, canaries):
        """canaries: rows with "place" and "value", as in canaries.json."""
        self.text_needles = []  # searched in a lower-cased copy of the body
        self.base64_needles = []  # searched as is, because base64 is case-sensitive
        for row in canaries:
            place, value = row["place"], row["value"]
            raw = value.encode()
            self.text_needles.append((place, value, "plain", raw.lower()))
            for variant in dict.fromkeys([raw, raw.lower()]):  # apps sometimes lower-case text
                self.text_needles.append((place, value, "hex", variant.hex().encode()))
                for name in HASHES:
                    digest = hashlib.new(name, variant).hexdigest().encode()
                    self.text_needles.append((place, value, name, digest))
                standard = base64_needles(variant)
                for needle in standard:
                    self.base64_needles.append((place, value, "base64", needle))
                for needle in base64_needles(variant, urlsafe=True):
                    if needle not in standard:
                        self.base64_needles.append((place, value, "base64url", needle))

    def find(self, body, content_encoding=None):
        """Return a sorted list of Match for every canary found in body."""
        found = {}
        for layer, data in unpack(body, content_encoding):
            views = [("", data)]
            if b"%" in data:
                views.append(("url-encoded", unquote_to_bytes(data)))
            if b"\\u00" in data:
                views.append(("json-escaped", _json_unescape(data)))

            for view_name, view in views:
                lowered = view.lower()
                hits = [n for n in self.text_needles if n[3] in lowered]
                hits += [n for n in self.base64_needles if n[3] in view]
                for place, value, form, _ in hits:
                    key = (place, form, layer)
                    if key in found:
                        continue  # already found in an earlier, simpler view
                    if view_name:
                        label = view_name if form == "plain" else f"{form}, {view_name}"
                    else:
                        label = form
                    found[key] = Match(place, value, label, layer)
        return sorted(found.values())
