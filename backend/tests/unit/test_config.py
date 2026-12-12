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
