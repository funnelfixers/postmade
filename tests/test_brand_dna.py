import unittest
from app import brand_dna


class BrandTests(unittest.TestCase):
    def test_existing(self):
        old = {"pillars": "learning"}
        brand_dna.validate(old)
        self.assertEqual(brand_dna.guidance(old), "")

    def test_mix(self):
        brand = {"positioning": "Build tools", "mix": "70% Coding\n30% Design"}
        brand_dna.validate(brand)
        for value in brand.values():
            self.assertIn(value, brand_dna.guidance(brand))

    def test_invalid(self):
        for mix in ["80% Design", "50% A\n50% a", "0% A\n100% B", "bad", None]:
            with self.assertRaises(ValueError):
                brand_dna.validate({"mix": mix})
