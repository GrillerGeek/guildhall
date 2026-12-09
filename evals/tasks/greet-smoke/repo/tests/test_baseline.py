import unittest


class Baseline(unittest.TestCase):
    def test_package_imports(self):
        import src.greetings  # noqa: F401
