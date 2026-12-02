import unittest

from contextcanary.canaries import ALPHABET, CANARY_RE, make_canary, new_canaries, place_of
from contextcanary.places import PLACES, get_place


class MakeCanaryTests(unittest.TestCase):
    def test_format(self):
        value = make_canary(get_place("clipboard"))
        self.assertRegex(value, r"^CC-CLP-[0-9A-Z]{12}$")
        self.assertTrue(CANARY_RE.fullmatch(value))

    def test_random_part_avoids_confusing_letters(self):
        for _ in range(200):
            random_part = make_canary(get_place("screen")).split("-")[2]
            for letter in "ILOU":
                self.assertNotIn(letter, random_part)
            self.assertTrue(set(random_part) <= set(ALPHABET))

    def test_values_change_every_time(self):
        place = get_place("password_web")
        values = {make_canary(place) for _ in range(100)}
        self.assertEqual(len(values), 100)


class NewCanariesTests(unittest.TestCase):
    def test_one_value_per_place(self):
        values = new_canaries()
        self.assertEqual(list(values), [p.id for p in PLACES])
        self.assertEqual(len(set(values.values())), len(PLACES))

    def test_each_value_carries_its_place_code(self):
        for place_id, value in new_canaries().items():
            self.assertEqual(value.split("-")[1], get_place(place_id).code)


class PlaceOfTests(unittest.TestCase):
    def test_round_trip(self):
        for place_id, value in new_canaries().items():
            self.assertEqual(place_of(value).id, place_id)

    def test_case_does_not_matter(self):
        value = make_canary(get_place("clipboard"))
        self.assertEqual(place_of(value.lower()).id, "clipboard")

    def test_not_a_canary(self):
        self.assertIsNone(place_of("hello world"))
        self.assertIsNone(place_of("CC-CLP-short"))
        self.assertIsNone(place_of("CC-XYZ-7K3M9Q2XW4HD"))  # no place has code XYZ


if __name__ == "__main__":
    unittest.main()
