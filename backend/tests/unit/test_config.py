import pytest
from pydantic import ValidationError

from tests.conftest import VALID_SEC_USER_AGENT, make_settings


@pytest.mark.parametrize(
    ("value", "expected_fragment"),
    [
        (None, "Not set"),
        ("", "Not set"),
        ("FinSight/0.1", "contact email"),
        ("FinSight/0.1 (contact@your-domain.example)", "placeholder"),
        ("FinSight/0.1 (admin@example.com)", "placeholder"),
        ("FinSight/0.1 (me@sub.example.org)", "placeholder"),
        ("FinSight/0.2 (you@your-own-domain.org)", "placeholder"),
        ("FinSight/0.2 (data-team@your-own-domain.org)", "placeholder"),
    ],
)
def test_sec_user_agent_rejects_missing_or_placeholder_contacts(
    value: str | None, expected_fragment: str
) -> None:
    issue = make_settings(sec_user_agent=value).sec_user_agent_issue()
    assert issue is not None
    assert issue.setting == "SEC_USER_AGENT"
    assert expected_fragment in issue.message


def test_sec_user_agent_accepts_real_looking_contact() -> None:
    assert make_settings(sec_user_agent=VALID_SEC_USER_AGENT).sec_user_agent_issue() is None


def test_missing_database_url_is_an_error_issue() -> None:
    issues = make_settings().configuration_issues()
    assert [(i.setting, i.severity) for i in issues] == [
        ("DATABASE_URL", "error"),
        ("SEC_USER_AGENT", "warning"),
    ]


def test_cors_origins_parse_from_comma_separated_string() -> None:
    settings = make_settings(cors_origins="http://a.test, http://b.test ,")
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_cors_wildcard_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(cors_origins="*")


def test_database_url_is_secret_in_repr() -> None:
    settings = make_settings(database_url="postgresql+psycopg://u:hunter2@db/x")
    assert "hunter2" not in repr(settings)


def test_fred_key_is_optional_and_unset_is_only_a_rate_issue() -> None:
    settings = make_settings(fred_api_key="  ")
    assert settings.fred_api_key is None
    assert [i.setting for i in settings.reference_rate_issues()] == ["FRED_API_KEY"]
    assert "FRED_API_KEY" not in {i.setting for i in settings.configuration_issues()}


def test_malformed_fred_key_is_reported_without_echoing_it() -> None:
    settings = make_settings(fred_api_key="Not-A-Key")
    issues = [i for i in settings.configuration_issues() if i.setting == "FRED_API_KEY"]
    assert len(issues) == 1
    assert "Not-A-Key" not in issues[0].message
    assert "Not-A-Key" not in repr(settings)


def test_well_formed_fred_key_has_no_issue() -> None:
    assert make_settings(fred_api_key="a" * 32).reference_rate_issues() == []
