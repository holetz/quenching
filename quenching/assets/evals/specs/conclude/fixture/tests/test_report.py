import unittest

from app.report import total


class Total(unittest.TestCase):
    def test_sums_the_items(self):
        self.assertEqual(total([1, 2.5]), 3.5)


if __name__ == "__main__":
    unittest.main()
