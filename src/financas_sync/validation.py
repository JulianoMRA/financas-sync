import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from financas_sync.config import ConfigError

Check = Callable[[Any], bool]


def is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def is_positive_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def is_fraction(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 1


def is_day(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 31


def is_month(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value) is not None


def is_date(value: Any) -> bool:
    if isinstance(value, date):
        return True
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def is_regex(value: Any) -> bool:
    if not is_text(value):
        return False
    try:
        re.compile(value)
    except re.error:
        return False
    return True


def is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def is_card_number(value: Any) -> bool:
    return is_text(value) or (isinstance(value, int) and not isinstance(value, bool))


def is_text_list(value: Any) -> bool:
    return isinstance(value, list) and all(is_text(item) for item in value)


def is_direction(value: Any) -> bool:
    return value in ("entrada", "saida")


@dataclass(frozen=True)
class Field:
    check: Check
    expected: str
    required: bool = False


@dataclass(frozen=True)
class Section:
    fields: Mapping[str, Field]
    nested: Mapping[str, "Section"] | None = None


NAME = Field(is_text, "texto", required=True)
AMOUNT = Field(is_positive_number, "número maior que zero", required=True)
PATTERN = Field(is_regex, "regex válida")
MONTH = Field(is_month, "mês YYYY-MM")
RECURRING = Section(
    {
        "nome": NAME,
        "valor": AMOUNT,
        "dia": Field(is_day, "dia de 1 a 31"),
        "padrao": PATTERN,
        "de": MONTH,
        "ate": MONTH,
        "cartao": Field(is_text, "texto"),
        "tolerancia": Field(is_fraction, "número de 0 a 1"),
    }
)
LIMIT = Section({"nome": NAME, "valor": AMOUNT, "categorias": Field(is_text_list, "lista de textos")})

PLANNING_SECTIONS: Mapping[str, Section] = {
    "cartao": Section(
        {
            "numero": Field(is_card_number, "texto ou número", required=True),
            "apelido": NAME,
            "vencimento": Field(is_day, "dia de 1 a 31", required=True),
            "fechamento": Field(is_day, "dia de 1 a 31", required=True),
            "legado": Field(is_bool, "true ou false"),
        }
    ),
    "entrada": RECURRING,
    "saida": RECURRING,
    "assinatura": RECURRING,
    "reserva": Section(
        {"de": Field(is_month, "mês YYYY-MM", required=True), "valor": AMOUNT, "dia": Field(is_day, "dia de 1 a 31")}
    ),
    "orcamento": Section(
        {"de": Field(is_month, "mês YYYY-MM", required=True), "limites": Field(lambda value: isinstance(value, list), "lista", required=True)},
        nested={"limites": LIMIT},
    ),
    "planejado": Section(
        {
            "nome": NAME,
            "valor": AMOUNT,
            "data": Field(is_date, "data YYYY-MM-DD", required=True),
            "padrao": PATTERN,
            "cartao": Field(is_text, "texto"),
        }
    ),
}
PLANNING_TABLES = ("apelidos",)

CATEGORY_SECTIONS: Mapping[str, Section] = {
    "regra": Section(
        {
            "padrao": Field(is_regex, "regex válida", required=True),
            "categoria": NAME,
            "valor": Field(is_positive_number, "número maior que zero"),
            "tipo": Field(is_direction, '"entrada" ou "saida"'),
            "conta": Field(is_text, "texto"),
        }
    ),
}
CATEGORY_TABLES = ("pluggy",)
CATEGORY_LISTS = ("variaveis",)


def validate_planning(data: Mapping[str, Any]) -> None:
    raise_if_any(validate(data, PLANNING_SECTIONS, PLANNING_TABLES, ()))


def validate_categories(data: Mapping[str, Any]) -> None:
    raise_if_any(validate(data, CATEGORY_SECTIONS, CATEGORY_TABLES, CATEGORY_LISTS))


def raise_if_any(errors: list[str]) -> None:
    if errors:
        raise ConfigError("\n".join(errors))


def validate(
    data: Mapping[str, Any], sections: Mapping[str, Section], tables: tuple[str, ...], text_lists: tuple[str, ...]
) -> list[str]:
    errors: list[str] = []
    for name, value in data.items():
        if name in sections:
            if not isinstance(value, list):
                errors.append(f'"{name}" deve ser uma lista [[{name}]]')
                continue
            for index, entry in enumerate(value, start=1):
                errors.extend(validate_entry(f"[[{name}]]", index, entry, sections[name]))
        elif name in tables:
            if not isinstance(value, dict) or not all(is_text(item) for item in value.values()):
                errors.append(f'[{name}]: deve ter só pares "texto" = "texto"')
        elif name in text_lists:
            if not is_text_list(value):
                errors.append(f'"{name}" deve ser uma lista de textos')
        else:
            errors.append(f'seção desconhecida "{name}"')
    return errors


def validate_entry(label: str, index: int, entry: Any, section: Section) -> list[str]:
    if not isinstance(entry, dict):
        return [f"{label} nº {index}: deve ser uma tabela"]
    name = entry.get("nome")
    where = f'{label} nº {index}' + (f' ("{name}")' if isinstance(name, str) else "")
    errors: list[str] = []
    for key in entry:
        if key not in section.fields:
            errors.append(f'{where}: campo desconhecido "{key}"')
    for key, field in section.fields.items():
        if key not in entry:
            if field.required:
                errors.append(f'{where}: falta o campo "{key}"')
        elif not field.check(entry[key]):
            errors.append(f'{where}: "{key}" deve ser {field.expected} (veio {entry[key]!r})')
    for key, nested in (section.nested or {}).items():
        for nested_index, nested_entry in enumerate(entry.get(key) or [], start=1):
            errors.extend(f"{where} > {error}" for error in validate_entry(key, nested_index, nested_entry, nested))
    return errors
