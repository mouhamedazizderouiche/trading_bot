import re


_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$")


def normalize_username(username: str) -> str:
    normalized = username.strip().lower()

    if not _USERNAME_PATTERN.fullmatch(normalized):
        raise ValueError(
            "Username must contain 3-64 characters: letters, digits, dots, "
            "underscores, or hyphens. It must start with a letter or digit."
        )

    return normalized


def validate_password(password: str, username: str) -> None:
    if not 14 <= len(password) <= 128:
        raise ValueError("Password must contain between 14 and 128 characters.")

    if password.casefold() == username.casefold():
        raise ValueError("Password must not be identical to the username.")

    if password.isspace():
        raise ValueError("Password cannot consist only of whitespace.")