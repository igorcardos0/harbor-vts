from harbor_api.create_user import validate


def test_accepts_a_valid_account() -> None:
    assert validate("ana@example.com", "admin", "long-enough-password") is None


def test_rejects_bad_email_role_and_short_password() -> None:
    assert validate("not-an-email", "admin", "long-enough-password") is not None
    assert validate("ana@example.com", "root", "long-enough-password") is not None
    assert validate("ana@example.com", "viewer", "short") is not None
