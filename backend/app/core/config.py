"""Environment-based configuration.

Values come from environment variables (and, for local development only, a repository-root
`.env` file). Secrets are typed as `SecretStr` so they never appear in reprs or logs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
_PLACEHOLDER_DOMAINS = re.compile(
    r"@([A-Za-z0-9-]+\.)*(example\.(com|org|net)|[A-Za-z0-9-]+\.example"
    r"|your-(own-)?domain\.[A-Za-z.]+)$",
    re.IGNORECASE,
)

# FRED API keys are 32 lower-case alphanumeric characters.
_FRED_KEY = re.compile(r"^[a-z0-9]{32}$")

Severity = Literal["warning", "error"]


@dataclass(frozen=True)
class ConfigurationIssue:
    setting: str
    severity: Severity
    message: str
    required_for: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    finsight_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    finsight_build_sha: str | None = None

    database_url: SecretStr | None = None
    database_connect_timeout_seconds: int = Field(default=3, ge=1, le=30)

    sec_user_agent: str | None = None
    sec_max_requests_per_second: float = Field(default=5, gt=0, le=10)
    sec_request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    sec_max_retries: int = Field(default=4, ge=0, le=10)
    # Days after which a company's companyfacts are re-fetched even when its submissions show
    # no new filings (SEC can republish companyfacts without a new filing).
    sec_facts_max_age_days: int = Field(default=7, ge=1, le=365)

    # Market data (Phase 4). Only "tiingo" is implemented. Unset means no automatic price
    # refresh; CSV price import works either way.
    market_data_provider: Literal["tiingo"] | None = None
    tiingo_api_key: SecretStr | None = None
    tiingo_request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    tiingo_max_retries: int = Field(default=2, ge=0, le=5)

    # Reference rates (Phase 5). Unset means no FRED refresh; CSV rate import works either way.
    fred_api_key: SecretStr | None = None
    fred_request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    fred_max_retries: int = Field(default=2, ge=0, le=5)

    # Shared deployments (Phase 8). Applied only when FINSIGHT_ENV is production: a local
    # instance has one user and no limits. 0 switches a limit off.
    rate_limit_per_minute: int = Field(default=300, ge=0, le=100_000)
    report_rate_limit_per_hour: int = Field(default=20, ge=0, le=10_000)
    # Generated reports older than this are deleted when a new one is created on a shared
    # deployment, and by `python -m app.cli reports prune` anywhere. 0 keeps them.
    report_retention_days: int = Field(default=30, ge=0, le=3650)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("cors_origins")
    @classmethod
    def _reject_wildcard(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError("CORS_ORIGINS must list explicit origins; '*' is not allowed")
        return value

    @field_validator(
        "database_url",
        "sec_user_agent",
        "finsight_build_sha",
        "market_data_provider",
        "tiingo_api_key",
        "fred_api_key",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    def sec_user_agent_issue(self) -> ConfigurationIssue | None:
        """Why SEC_USER_AGENT cannot be used yet, or None if it is acceptable.

        The SEC fair-access policy requires a User-Agent that identifies the requester with a
        real contact. FinSight never invents one, so placeholders are rejected.
        """
        required_for = "SEC EDGAR ingestion"
        value = self.sec_user_agent
        if value is None:
            return ConfigurationIssue(
                "SEC_USER_AGENT",
                "warning",
                "Not set. Provide an application name and a contact email you control.",
                required_for,
            )
        match = _EMAIL.search(value)
        if match is None:
            return ConfigurationIssue(
                "SEC_USER_AGENT", "warning", "Must include a contact email address.", required_for
            )
        if _PLACEHOLDER_DOMAINS.search(match.group(0)):
            return ConfigurationIssue(
                "SEC_USER_AGENT",
                "warning",
                "Uses a placeholder email domain; replace it with a real contact.",
                required_for,
            )
        return None

    @property
    def local_features_enabled(self) -> bool:
        """Portfolio and raw-price features have no login yet, so they run only locally."""
        return self.finsight_env in ("development", "test")

    def market_data_issues(self) -> list[ConfigurationIssue]:
        """What blocks automatic price refresh. CSV import needs none of these settings."""
        required_for = "Tiingo price refresh"
        issues: list[ConfigurationIssue] = []
        if self.market_data_provider != "tiingo":
            issues.append(
                ConfigurationIssue(
                    "MARKET_DATA_PROVIDER",
                    "warning",
                    "Not set to tiingo, so automatic price refresh is off. "
                    "CSV price import still works.",
                    required_for,
                )
            )
        if self.tiingo_api_key is None:
            issues.append(
                ConfigurationIssue(
                    "TIINGO_API_KEY",
                    "warning",
                    "Not set. Create a key in your own Tiingo account and set it in the "
                    "environment; it is never stored in the database.",
                    required_for,
                )
            )
        return issues

    def reference_rate_issues(self) -> list[ConfigurationIssue]:
        """What blocks FRED rate refresh. CSV rate import needs none of these settings."""
        required_for = "FRED risk-free rate refresh"
        key = self.fred_api_key
        if key is None:
            return [
                ConfigurationIssue(
                    "FRED_API_KEY",
                    "warning",
                    "Not set. Request a free key in your own FRED account and set it in the "
                    "environment; it is never stored in the database. CSV rate import still "
                    "works.",
                    required_for,
                )
            ]
        if not _FRED_KEY.match(key.get_secret_value()):
            return [
                ConfigurationIssue(
                    "FRED_API_KEY",
                    "warning",
                    "Does not look like a FRED key (32 lower-case letters and digits), so no "
                    "request is sent with it.",
                    required_for,
                )
            ]
        return []

    def configuration_issues(self) -> list[ConfigurationIssue]:
        issues: list[ConfigurationIssue] = []
        if self.database_url is None:
            issues.append(
                ConfigurationIssue(
                    "DATABASE_URL",
                    "error",
                    "Not set. The API cannot reach PostgreSQL.",
                    "All database-backed endpoints",
                )
            )
        sec_issue = self.sec_user_agent_issue()
        if sec_issue is not None:
            issues.append(sec_issue)
        # Only an inconsistent market-data setup is an issue here: prices are optional.
        if self.market_data_provider == "tiingo" and self.tiingo_api_key is None:
            issues.extend(i for i in self.market_data_issues() if i.setting == "TIINGO_API_KEY")
        # A FRED key that is set but malformed is a mistake worth surfacing; an unset key is not.
        if self.fred_api_key is not None:
            issues.extend(self.reference_rate_issues())
        return issues


@lru_cache
def get_settings() -> Settings:
    return Settings()
