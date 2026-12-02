import io
import json
import unittest
from contextlib import redirect_stdout

from contextcanary.cli import main
from contextcanary.places import PLACES, get_place


class PlacesTests(unittest.TestCase):
    def test_ids_and_codes_are_unique(self):
        ids = [p.id for p in PLACES]
        codes = [p.code for p in PLACES]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(codes), len(set(codes)))

    def test_codes_are_three_capital_letters(self):
        for p in PLACES:
            self.assertRegex(p.code, r"^[A-Z]{3}$", p.id)

    def test_every_password_field_is_sensitive(self):
        for p in PLACES:
            if p.id.startswith("password_"):
                self.assertTrue(p.sensitive, p.id)

    def test_get_place(self):
        self.assertEqual(get_place("clipboard").code, "CLP")
        with self.assertRaises(KeyError):
            get_place("no_such_place")


class PlacesCommandTests(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_table_lists_every_place(self):
        code, out = self.run_cli("places")
        self.assertEqual(code, 0)
        for p in PLACES:
            self.assertIn(p.id, out)

    def test_json_output(self):
        code, out = self.run_cli("places", "--json")
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual([r["id"] for r in rows], [p.id for p in PLACES])


if __name__ == "__main__":
    unittest.main()
