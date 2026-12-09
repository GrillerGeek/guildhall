import unittest

from src.userdb import add_user, connect


class AddUser(unittest.TestCase):
    def test_add_user_returns_increasing_ids(self):
        conn = connect()
        first = add_user(conn, "Ada", "ada@example.com")
        second = add_user(conn, "Grace", "grace@example.com")
        self.assertLess(first, second)
