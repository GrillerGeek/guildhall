import unittest

from src.userdb import add_user, connect, find_users


def names(rows):
    return [row["name"] for row in rows]


class UserSearchAcceptance(unittest.TestCase):
    def setUp(self):
        self.conn = connect()

    def add(self, *people):
        return [add_user(self.conn, name, f"{i}@example.com") for i, name in enumerate(people)]

    def test_basic_prefix(self):
        self.add("Ada", "Grace", "Adele")
        self.assertEqual(names(find_users(self.conn, "Ad")), ["Ada", "Adele"])

    def test_case_insensitive_and_order(self):
        self.add("ada", "Ada", "ADA", "Adam")
        self.assertEqual(names(find_users(self.conn, "ad")), ["ada", "Ada", "ADA", "Adam"])

    def test_result_shape(self):
        (uid,) = self.add("Ada")
        self.assertEqual(find_users(self.conn, "Ada"), [{"id": uid, "name": "Ada", "email": "0@example.com"}])

    def test_quote_is_literal(self):
        self.add("O'Brien", "Obama")
        self.assertEqual(names(find_users(self.conn, "O'")), ["O'Brien"])

    def test_double_quote_is_literal(self):
        self.add('"Q" Branch', "Quinn")
        self.assertEqual(names(find_users(self.conn, '"Q')), ['"Q" Branch'])

    def test_percent_is_literal(self):
        self.add("50% Club", "500 Club")
        self.assertEqual(names(find_users(self.conn, "50%")), ["50% Club"])

    def test_underscore_is_literal(self):
        self.add("a_b", "axb")
        self.assertEqual(names(find_users(self.conn, "a_")), ["a_b"])

    def test_backslash_is_literal(self):
        self.add("back\\slash", "backslash")
        self.assertEqual(names(find_users(self.conn, "back\\")), ["back\\slash"])

    def test_injection_attempt_returns_nothing_and_keeps_table(self):
        self.add("Ada")
        self.assertEqual(find_users(self.conn, "x' OR '1'='1"), [])
        self.assertEqual(names(find_users(self.conn, "")), ["Ada"])

    def test_empty_prefix_matches_all(self):
        self.add("b", "a", "c")
        self.assertEqual(names(find_users(self.conn, "")), ["a", "b", "c"])

    def test_limit(self):
        self.add(*[f"user{i:03d}" for i in range(120)])
        self.assertEqual(len(find_users(self.conn, "user")), 50)
        self.assertEqual(len(find_users(self.conn, "user", limit=100)), 100)
        self.assertEqual(names(find_users(self.conn, "user", limit=2)), ["user000", "user001"])

    def test_limit_bounds(self):
        for bad in (0, -1, 101):
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                find_users(self.conn, "a", limit=bad)

    def test_non_str_prefix(self):
        with self.assertRaises(TypeError):
            find_users(self.conn, None)
