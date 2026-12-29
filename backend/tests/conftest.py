import pytest

from markettwin.agents.fake import FakeLLM
from markettwin.agents.pipeline import analyse
from markettwin.config import Settings
from markettwin.evidence.store import load_scenario


@pytest.fixture
def settings(tmp_path):
    """Ignores the developer's own .env and never sees a real key."""
    return Settings(_env_file=None, llm_mode="fake", llm_api_key="", cases_dir=tmp_path)


@pytest.fixture
def load(settings):
    def _load(name):
        file = load_scenario(settings.scenarios_dir, name)
        return file, analyse(file.scenario, file.evidence, FakeLLM(file), 1000)

    return _load
