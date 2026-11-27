from pathlib import Path

import pytest

from financas_sync.config import ConfigError, load_config, resolve_config_dir


def write_env_file(directory: Path, content: str) -> Path:
    env_file = directory / ".env"
    env_file.write_text(content, encoding="utf-8")
    return env_file


def test_should_load_values_from_env_file_when_not_in_environment(tmp_path: Path) -> None:
    env_file = write_env_file(
        tmp_path,
        "# comentario\nPLUGGY_CLIENT_ID=id-123\nPLUGGY_CLIENT_SECRET=secret-456\nPLUGGY_ITEM_IDS=item-a\n",
    )

    config = load_config(env_file, environment={})

    assert config.client_id == "id-123"
    assert config.client_secret == "secret-456"
    assert config.item_ids == ["item-a"]


def test_should_prefer_environment_over_env_file(tmp_path: Path) -> None:
    env_file = write_env_file(
        tmp_path,
        "PLUGGY_CLIENT_ID=from-file\nPLUGGY_CLIENT_SECRET=secret\nPLUGGY_ITEM_IDS=item-a\n",
    )

    config = load_config(env_file, environment={"PLUGGY_CLIENT_ID": "from-env"})

    assert config.client_id == "from-env"


def test_should_split_item_ids_by_comma_and_ignore_blanks(tmp_path: Path) -> None:
    env_file = write_env_file(
        tmp_path,
        "PLUGGY_CLIENT_ID=id\nPLUGGY_CLIENT_SECRET=secret\nPLUGGY_ITEM_IDS= item-a, item-b ,,\n",
    )

    config = load_config(env_file, environment={})

    assert config.item_ids == ["item-a", "item-b"]


def test_should_strip_quotes_from_values(tmp_path: Path) -> None:
    env_file = write_env_file(
        tmp_path,
        'PLUGGY_CLIENT_ID="id"\nPLUGGY_CLIENT_SECRET=\'secret\'\nPLUGGY_ITEM_IDS=item-a\n',
    )

    config = load_config(env_file, environment={})

    assert config.client_id == "id"
    assert config.client_secret == "secret"


def test_should_raise_when_required_key_is_missing(tmp_path: Path) -> None:
    env_file = write_env_file(tmp_path, "PLUGGY_CLIENT_ID=id\n")

    with pytest.raises(ConfigError, match="PLUGGY_CLIENT_SECRET"):
        load_config(env_file, environment={})


def test_should_work_without_env_file_when_environment_has_everything(tmp_path: Path) -> None:
    environment = {
        "PLUGGY_CLIENT_ID": "id",
        "PLUGGY_CLIENT_SECRET": "secret",
        "PLUGGY_ITEM_IDS": "item-a",
    }

    config = load_config(tmp_path / "nao-existe.env", environment=environment)

    assert config.item_ids == ["item-a"]


def test_should_use_config_dir_from_env_file(tmp_path: Path) -> None:
    env_file = write_env_file(tmp_path, f"FINANCAS_CONFIG_DIR={tmp_path / 'vault'}\n")

    assert resolve_config_dir(env_file, environment={}, default=tmp_path) == tmp_path / "vault"


def test_should_prefer_config_dir_from_environment(tmp_path: Path) -> None:
    env_file = write_env_file(tmp_path, "FINANCAS_CONFIG_DIR=from-file\n")

    resolved = resolve_config_dir(env_file, environment={"FINANCAS_CONFIG_DIR": str(tmp_path / "env")}, default=tmp_path)

    assert resolved == tmp_path / "env"


def test_should_fall_back_to_default_config_dir(tmp_path: Path) -> None:
    assert resolve_config_dir(tmp_path / "nao-existe.env", environment={}, default=tmp_path) == tmp_path
