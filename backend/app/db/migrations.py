"""Compare the database's applied Alembic revision with the code's migration head."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.script.revision import ResolutionError
from alembic.util.exc import CommandError
from sqlalchemy import Connection

BACKEND_DIR = Path(__file__).resolve().parents[2]


def alembic_config(database_url: str | None = None) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    if database_url is not None:
        # Escape '%' for ConfigParser interpolation.
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


@dataclass(frozen=True)
class MigrationState:
    current: str | None
    head: str | None
    known_revision: bool

    @property
    def up_to_date(self) -> bool:
        return self.current is not None and self.current == self.head


def migration_state(connection: Connection) -> MigrationState:
    script = ScriptDirectory.from_config(alembic_config())
    head = script.get_current_head()
    current_heads = MigrationContext.configure(connection).get_current_heads()
    current = current_heads[0] if len(current_heads) == 1 else None
    return MigrationState(current=current, head=head, known_revision=_is_known(script, current))


def _is_known(script: ScriptDirectory, revision: str | None) -> bool:
    if revision is None:
        return True
    try:
        return script.get_revision(revision) is not None
    except (CommandError, ResolutionError):
        # The database was migrated by code newer than (or diverged from) this build.
        return False
