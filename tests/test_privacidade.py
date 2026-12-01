"""Trava de privacidade: nenhum arquivo versionado pode conter dado pessoal.

A lista de padrões proibidos fica em `.dados-pessoais` (uma regex por linha, `#` comenta),
na raiz do repositório e fora do git, porque ela mesma é dado pessoal. Sem o arquivo,
o teste é pulado: quem clona o projeto não tem a lista de quem o escreveu.
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DENYLIST = ROOT / ".dados-pessoais"


def forbidden_patterns(text: str) -> list[re.Pattern[str]]:
    lines = (line.strip() for line in text.splitlines())
    return [re.compile(line, re.IGNORECASE) for line in lines if line and not line.startswith("#")]


def leaks(files: dict[str, str], patterns: list[re.Pattern[str]]) -> list[str]:
    found = []
    for name, content in files.items():
        for number, line in enumerate(content.splitlines(), start=1):
            if any(pattern.search(line) for pattern in patterns):
                found.append(f"{name}:{number}")
    return found


def tracked_files() -> dict[str, str]:
    names = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    files = {}
    for name in names:
        try:
            files[name] = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
    return files


def test_should_ignore_comments_and_blank_lines_in_denylist():
    patterns = forbidden_patterns("# nomes\n\nFULANO\n  BELTRANO  \n")
    assert [pattern.pattern for pattern in patterns] == ["FULANO", "BELTRANO"]


def test_should_point_file_and_line_when_a_pattern_leaks():
    files = {"tests/test_x.py": "ok\npix de fulano\nok", "README.md": "nada"}
    assert leaks(files, forbidden_patterns("FULANO")) == ["tests/test_x.py:2"]


def test_should_find_nothing_when_files_are_clean():
    assert leaks({"a.py": "Ana Pereira"}, forbidden_patterns("FULANO")) == []


@pytest.mark.skipif(not DENYLIST.exists(), reason="sem .dados-pessoais (só existe na máquina do autor)")
def test_should_keep_personal_data_out_of_versioned_files():
    patterns = forbidden_patterns(DENYLIST.read_text(encoding="utf-8"))
    assert leaks(tracked_files(), patterns) == []
