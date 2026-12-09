import unittest

from src.greetings import greet


class GreetAcceptance(unittest.TestCase):
    def test_trims_surrounding_whitespace(self):
        self.assertEqual(greet("  Ada  "), "Hello, Ada!")

    def test_keeps_inner_whitespace(self):
        self.assertEqual(greet("Ada  Lovelace"), "Hello, Ada  Lovelace!")

    def test_empty_name(self):
        self.assertEqual(greet(""), "Hello, adventurer!")

    def test_whitespace_only_name(self):
        self.assertEqual(greet(" \t\n "), "Hello, adventurer!")

    def test_unicode_preserved(self):
        self.assertEqual(greet("Zoë"), "Hello, Zoë!")

    def test_plain_name(self):
        self.assertEqual(greet("Bruga"), "Hello, Bruga!")
