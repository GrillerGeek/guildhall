import unittest

from src.pagination import page_count, paginate


class Pagination(unittest.TestCase):
    def test_even_split(self):
        self.assertEqual(page_count(20, 10), 2)

    def test_second_page(self):
        items = list(range(20))
        self.assertEqual(paginate(items, 2, 10), list(range(10, 20)))

    def test_rejects_non_positive_per_page(self):
        with self.assertRaises(ValueError):
            page_count(10, 0)
