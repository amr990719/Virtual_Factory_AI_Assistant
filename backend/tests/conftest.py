import pytest

from factory.domain.config import FactoryConfig, load_config


@pytest.fixture(scope="session")
def config() -> FactoryConfig:
    return load_config()
