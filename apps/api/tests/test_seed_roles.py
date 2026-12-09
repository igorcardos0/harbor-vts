from harbor_api.seed import USERS, users_from_env


def test_no_filter_seeds_every_role() -> None:
    assert users_from_env(None) == USERS
    assert users_from_env("") == USERS


def test_filter_keeps_only_the_requested_roles() -> None:
    assert users_from_env("viewer") == (("viewer@harbor.local", "viewer"),)
    assert [r for _, r in users_from_env("operator, viewer")] == ["operator", "viewer"]


def test_none_seeds_no_account() -> None:
    assert users_from_env("none") == ()
