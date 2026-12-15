import pytest

from app.tests.conftest import validate_test_database_url


@pytest.fixture(autouse=True)
def reset_database() -> None:
    """Keep these argument-validation unit tests from invoking destructive DB fixtures."""


def test_missing_test_database_url_is_rejected() -> None:
    with pytest.raises(pytest.UsageError, match="TEST_DATABASE_URL is required"):
        validate_test_database_url(None)

    with pytest.raises(pytest.UsageError, match="TEST_DATABASE_URL is required"):
        validate_test_database_url("  ")


def test_supabase_test_database_url_is_rejected() -> None:
    url = "postgresql+asyncpg://postgres:password@project-ref.supabase.co:5432/daraz_vendor_test"
    with pytest.raises(pytest.UsageError, match="cannot point to Supabase"):
        validate_test_database_url(url)


def test_remote_test_database_url_is_rejected() -> None:
    url = "postgresql+asyncpg://postgres:password@db.example.com:5432/daraz_vendor_test"
    with pytest.raises(pytest.UsageError, match="remote/shared hosts are forbidden"):
        validate_test_database_url(url)


def test_host_override_is_rejected() -> None:
    url = (
        "postgresql+asyncpg://daraz_test:daraz_test_only@"
        "127.0.0.1:55432/daraz_vendor_test?host=db.example.com"
    )
    with pytest.raises(pytest.UsageError, match="resolve to a local test database host"):
        validate_test_database_url(url)


def test_port_override_is_rejected() -> None:
    url = (
        "postgresql+asyncpg://daraz_test:daraz_test_only@"
        "127.0.0.1:55432/daraz_vendor_test?port=6432"
    )
    with pytest.raises(pytest.UsageError, match="query parameters are forbidden"):
        validate_test_database_url(url)


def test_multi_host_override_is_rejected() -> None:
    url = (
        "postgresql+asyncpg://daraz_test:daraz_test_only@"
        "127.0.0.1:55432/daraz_vendor_test?host=localhost&host=db.example.com"
    )
    with pytest.raises(pytest.UsageError):
        validate_test_database_url(url)


def test_multi_host_authority_is_rejected() -> None:
    url = (
        "postgresql+asyncpg://daraz_test:daraz_test_only@localhost,db.example.com/daraz_vendor_test"
    )
    with pytest.raises(pytest.UsageError):
        validate_test_database_url(url)


def test_unexpected_connection_option_is_rejected() -> None:
    url = (
        "postgresql+asyncpg://daraz_test:daraz_test_only@"
        "localhost:55432/daraz_vendor_test?sslmode=require"
    )
    with pytest.raises(pytest.UsageError, match="query parameters are forbidden"):
        validate_test_database_url(url)


def test_invalid_scheme_is_rejected() -> None:
    url = "postgresql://daraz_test:daraz_test_only@127.0.0.1:55432/daraz_vendor_test"
    with pytest.raises(pytest.UsageError, match="postgresql\\+asyncpg"):
        validate_test_database_url(url)


def test_valid_local_test_database_url_is_accepted() -> None:
    url = "postgresql+asyncpg://daraz_test:daraz_test_only@localhost:55432/daraz_vendor_test"
    assert validate_test_database_url(url) == url


def test_valid_local_url_without_explicit_port_is_accepted() -> None:
    url = "postgresql+asyncpg://daraz_test:daraz_test_only@localhost/daraz_vendor_test"
    assert validate_test_database_url(url) == url


def test_malformed_url_is_rejected() -> None:
    url = "postgresql+asyncpg://daraz_test:daraz_test_only@[::1/daraz_vendor_test"
    with pytest.raises(pytest.UsageError, match="malformed"):
        validate_test_database_url(url)


def test_invalid_effective_port_is_rejected() -> None:
    url = "postgresql+asyncpg://daraz_test:daraz_test_only@localhost:70000/daraz_vendor_test"
    with pytest.raises(pytest.UsageError):
        validate_test_database_url(url)


def test_non_dedicated_test_database_name_is_rejected() -> None:
    url = "postgresql+asyncpg://daraz_test:daraz_test_only@localhost:55432/daraz_vendor"
    with pytest.raises(pytest.UsageError, match="dedicated database"):
        validate_test_database_url(url)
