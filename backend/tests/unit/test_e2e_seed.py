"""The end-to-end seeder refuses any database whose name does not end in _e2e."""

import pytest

from tests.e2e_seed import seed


@pytest.mark.parametrize("name", ["finsight", "finsight_test", "e2e_finsight", "finsight_e2e_old"])
def test_refuses_databases_not_named_for_e2e(name: str) -> None:
    with pytest.raises(SystemExit, match="must end in _e2e"):
        seed(f"postgresql+psycopg://user:pass@localhost:5432/{name}")
