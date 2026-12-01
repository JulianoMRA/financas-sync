from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED_KEYS = ("PLUGGY_CLIENT_ID", "PLUGGY_CLIENT_SECRET", "PLUGGY_ITEM_IDS")


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    client_id: str
    client_secret: str
    item_ids: list[str]


def load_config(env_file: Path, environment: Mapping[str, str]) -> Config:
    values = {**read_env_file(env_file), **{key: environment[key] for key in REQUIRED_KEYS if key in environment}}
    missing = [key for key in REQUIRED_KEYS if not values.get(key)]
    if missing:
        raise ConfigError(f"Faltam variáveis no .env: {', '.join(missing)}")
    return Config(
        client_id=values["PLUGGY_CLIENT_ID"],
        client_secret=values["PLUGGY_CLIENT_SECRET"],
        item_ids=[item_id.strip() for item_id in values["PLUGGY_ITEM_IDS"].split(",") if item_id.strip()],
    )


def read_env_file(env_file: Path) -> dict[str, str]:
    if not env_file.exists():
        return {}
    values: dict[str, str] = {}
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


CONFIG_DIR_KEY = "FINANCAS_CONFIG_DIR"


def resolve_config_dir(env_file: Path, environment: Mapping[str, str], default: Path) -> Path:
    value = environment.get(CONFIG_DIR_KEY) or read_env_file(env_file).get(CONFIG_DIR_KEY)
    return Path(value) if value else default


SECRET_EXPIRY_KEY = "PLUGGY_SECRET_EXPIRES_AT"


def secret_expiry(env_file: Path, environment: Mapping[str, str]) -> date | None:
    value = environment.get(SECRET_EXPIRY_KEY) or read_env_file(env_file).get(SECRET_EXPIRY_KEY)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ConfigError(f"{SECRET_EXPIRY_KEY} deve ser uma data YYYY-MM-DD (veio {value!r})") from error
