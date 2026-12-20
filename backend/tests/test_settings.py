"""Settings come from the environment, and contain secrets."""

import pytest
from pydantic import ValidationError

from factory.api.settings import load_settings


@pytest.mark.parametrize("token", ["admin-SECRET-0123456789", "short-SECRET"])
def test_a_wrong_setting_never_prints_a_secret(monkeypatch: pytest.MonkeyPatch, token: str) -> None:
    monkeypatch.delenv("FACTORY_NEO4J_PASSWORD", raising=False)
    monkeypatch.setenv("FACTORY_POSTGRES_PASSWORD", "pg-SECRET")
    monkeypatch.setenv("FACTORY_ADMIN_TOKEN", token)
    with pytest.raises(ValidationError) as caught:
        load_settings()
    assert "neo4j_password" in str(caught.value)  # it does say what is wrong
    assert "SECRET" not in str(caught.value)
