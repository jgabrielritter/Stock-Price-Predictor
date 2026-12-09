import pytest

from app.models import DataSource
from app.models.data_source import find_secret_like_keys


def test_secret_like_keys_are_found_at_any_depth() -> None:
    config = {
        "base_url": "https://x",
        "auth": {"api_key": "k"},
        "items": [{"client_secret": "s"}, {"ok": 1}],
        "TOKEN": "t",
    }
    assert sorted(find_secret_like_keys(config)) == [
        "TOKEN",
        "auth.api_key",
        "items[0].client_secret",
    ]


def test_plain_configuration_is_accepted() -> None:
    source = DataSource(
        configuration={"base_urls": ["https://data.sec.gov"], "required_settings": []}
    )
    assert source.configuration["base_urls"] == ["https://data.sec.gov"]


def test_configuration_with_credentials_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not contain credentials"):
        DataSource(configuration={"api_key": "should-be-in-env"})
