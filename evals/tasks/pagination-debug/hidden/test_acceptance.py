import unittest

from src.pagination import page_count, paginate


class PaginationAcceptance(unittest.TestCase):
    def test_partial_last_page_counted(self):
        self.assertEqual(page_count(25, 10), 3)
        self.assertEqual(page_count(1, 10), 1)

    def test_exact_and_empty(self):
        self.assertEqual(page_count(20, 10), 2)
        self.assertEqual(page_count(0, 10), 0)

    def test_last_partial_page_reachable(self):
        items = list(range(25))
        self.assertEqual(paginate(items, 3, 10), [20, 21, 22, 23, 24])

    def test_out_of_range_pages(self):
        items = list(range(25))
        for page in (0, 4):
            with self.subTest(page=page), self.assertRaises(ValueError):
                paginate(items, page, 10)

    def test_existing_behaviour_kept(self):
        self.assertEqual(paginate(list(range(20)), 2, 10), list(range(10, 20)))
        with self.assertRaises(ValueError):
            page_count(10, 0)
