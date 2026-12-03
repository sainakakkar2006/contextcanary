import base64
import gzip
import hashlib
import json
import unittest
from urllib.parse import quote

from contextcanary.matcher import Matcher, base64_needles

CLIPBOARD = "CC-CLP-HM1E9RA5F2KH"
PASSWORD = "CC-PWW-QTTAR83KHJSZ"
ROWS = [
    {"place": "clipboard", "value": CLIPBOARD},
    {"place": "password_web", "value": PASSWORD},
]


def forms_found(body, **kwargs):
    return {(m.place, m.form, m.layer) for m in Matcher(ROWS).find(body, **kwargs)}


class PlainTests(unittest.TestCase):
    def test_inside_json(self):
        body = json.dumps({"context": {"clipboard": f"copied {CLIPBOARD} here"}}).encode()
        self.assertEqual(forms_found(body), {("clipboard", "plain", "raw")})

    def test_lower_case_still_matches(self):
        body = f"text={CLIPBOARD.lower()}".encode()
        self.assertIn(("clipboard", "plain", "raw"), forms_found(body))

    def test_two_canaries_in_one_body(self):
        body = f"{CLIPBOARD} and {PASSWORD}".encode()
        places = {place for place, _, _ in forms_found(body)}
        self.assertEqual(places, {"clipboard", "password_web"})

    def test_nothing_found(self):
        self.assertEqual(forms_found(b'{"text": "hello world"}'), set())

    def test_part_of_a_value_does_not_match(self):
        self.assertEqual(forms_found(CLIPBOARD[:12].encode()), set())

    def test_canary_from_another_run_does_not_match(self):
        self.assertEqual(forms_found(b"CC-CLP-0000000000AA"), set())


class EncodedTests(unittest.TestCase):
    def test_url_encoded(self):
        body = ("q=" + quote(f"copied: {CLIPBOARD}!", safe="")).encode()
        body = body.replace(b"-", b"%2D")  # make sure the value itself is escaped
        self.assertIn(("clipboard", "url-encoded", "raw"), forms_found(body))

    def test_json_escaped(self):
        escaped = "".join(f"\\u{ord(c):04x}" for c in CLIPBOARD)
        body = ('{"t": "' + escaped + '"}').encode()
        self.assertIn(("clipboard", "json-escaped", "raw"), forms_found(body))

    def test_base64_at_every_offset(self):
        for prefix in (b"", b"a", b"ab", b"abc"):
            message = prefix + f"clipboard={CLIPBOARD};".encode()
            body = b'{"blob": "' + base64.b64encode(message) + b'"}'
            self.assertIn(("clipboard", "base64", "raw"), forms_found(body), prefix)

    def test_base64url(self):
        # "???" encodes to "Pz8/" in standard base64 and "Pz8_" in base64url,
        # so this message has characters that differ between the two.
        message = f"???{PASSWORD}???".encode()
        body = base64.urlsafe_b64encode(message)
        found = forms_found(body)
        self.assertTrue(
            ("password_web", "base64url", "raw") in found or ("password_web", "base64", "raw") in found
        )

    def test_base64_inside_a_url_query(self):
        body = b"/collect?d=" + quote(base64.b64encode(f"x{CLIPBOARD}".encode())).encode()
        found = {form for place, form, _ in forms_found(body) if place == "clipboard"}
        self.assertTrue(found & {"base64", "base64, url-encoded"})

    def test_hex(self):
        body = ("payload=" + CLIPBOARD.encode().hex().upper()).encode()
        self.assertIn(("clipboard", "hex", "raw"), forms_found(body))

    def test_hashes(self):
        for name in ("md5", "sha1", "sha256"):
            digest = hashlib.new(name, CLIPBOARD.encode()).hexdigest()
            self.assertIn(("clipboard", name, "raw"), forms_found(f'{{"h": "{digest}"}}'.encode()))

    def test_hash_of_lower_cased_value(self):
        digest = hashlib.sha256(CLIPBOARD.lower().encode()).hexdigest()
        self.assertIn(("clipboard", "sha256", "raw"), forms_found(digest.encode()))


class CompressedTests(unittest.TestCase):
    def test_gzip_body(self):
        body = gzip.compress(json.dumps({"ctx": CLIPBOARD}).encode())
        self.assertEqual(forms_found(body), {("clipboard", "plain", "gzip")})

    def test_base64_inside_gzip(self):
        body = gzip.compress(base64.b64encode(f"pw={PASSWORD}".encode()))
        self.assertIn(("password_web", "base64", "gzip"), forms_found(body))


class Base64NeedleTests(unittest.TestCase):
    def test_needles_appear_in_real_encodings(self):
        data = CLIPBOARD.encode()
        needles = base64_needles(data)
        for prefix in (b"", b"x", b"xy"):
            encoded = base64.b64encode(prefix + data + b"tail")
            self.assertTrue(any(n in encoded for n in needles), prefix)


if __name__ == "__main__":
    unittest.main()
