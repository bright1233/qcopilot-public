from pathlib import Path

from app.core.config import Settings, get_settings


def test_config_no_longer_eagerly_constructs_module_settings() -> None:
    source = Path(__file__).parents[1] / "app" / "core" / "config.py"
    content = source.read_text(encoding="utf-8")
    assert "settings = get_settings()" not in content
    assert "def __getattr__(name: str) -> Settings:" in content


def test_settings_can_be_constructed_in_isolated_test_context() -> None:
    first = Settings(_env_file=None, app_name="first")
    second = Settings(_env_file=None, app_name="second")
    assert first.app_name == "first"
    assert second.app_name == "second"
    assert first is not second
    assert get_settings(env_file=None).app_name != ""
