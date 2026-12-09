import harbor_common


def test_package_exposes_version() -> None:
    assert harbor_common.__version__ == "0.1.0"
