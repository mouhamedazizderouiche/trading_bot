import unittest

from app.domains.authentication.services.password_policy import (
    normalize_username,
    validate_password,
)


class UsernameNormalizationTests(unittest.TestCase):

    def test_normalizes_username(self):
        self.assertEqual(normalize_username("  Admin.User  "), "admin.user")

    def test_normalizes_mixed_case_username(self):
        self.assertEqual(normalize_username("TeSt-AdMiN"), "test-admin")

    def test_rejects_invalid_usernames(self):
        for username in ["ab", "admin user", "-admin", "admin!", ""]:
            with self.subTest(username=username):
                with self.assertRaises(ValueError):
                    normalize_username(username)

    def test_rejects_username_longer_than_64_characters(self):
        with self.assertRaises(ValueError):
            normalize_username("a" * 65)


class PasswordPolicyTests(unittest.TestCase):

    def test_accepts_valid_password(self):
        validate_password("A-Strong-Password-2026!", "admin")

    def test_rejects_short_password(self):
        with self.assertRaises(ValueError):
            validate_password("short", "admin")

    def test_rejects_password_longer_than_128_characters(self):
        with self.assertRaises(ValueError):
            validate_password("A" * 129, "admin")

    def test_rejects_whitespace_only_password(self):
        with self.assertRaises(ValueError):
            validate_password(" " * 14, "admin")

    def test_rejects_password_identical_to_username(self):
        with self.assertRaises(ValueError):
            validate_password("Admin.User", "admin.user")

    def test_allows_password_containing_whitespace(self):
        validate_password("Strong Password 2026!", "admin")


if __name__ == "__main__":
    unittest.main()