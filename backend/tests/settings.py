from typing import Any

from pydantic_settings import BaseSettings


def load_test_settings[SettingsType: BaseSettings](settings_type: type[SettingsType], **values: Any) -> SettingsType:
    return settings_type(_env_file=None, **values)
