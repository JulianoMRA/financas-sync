from pathlib import Path

import pytest

from financas_sync.markdown import BEGIN, END, MarkdownError, replace_generated_block


def test_should_replace_only_the_generated_block(tmp_path: Path) -> None:
    note = tmp_path / "2026-12.md"
    note.write_text(f"# Dezembro\n\nNota minha.\n\n{BEGIN}\nvelho\n{END}\n\n## Contexto\nfica.\n", encoding="utf-8")

    replace_generated_block(note, "novo")

    assert note.read_text(encoding="utf-8") == f"# Dezembro\n\nNota minha.\n\n{BEGIN}\nnovo\n{END}\n\n## Contexto\nfica.\n"


def test_should_add_the_block_after_the_title_when_missing(tmp_path: Path) -> None:
    note = tmp_path / "2026-12.md"
    note.write_text("---\ntype: financeiro\n---\n\n# Dezembro\n\nNota minha.\n", encoding="utf-8")

    replace_generated_block(note, "novo")

    assert note.read_text(encoding="utf-8") == f"---\ntype: financeiro\n---\n\n# Dezembro\n\n{BEGIN}\nnovo\n{END}\n\nNota minha.\n"


def test_should_create_the_note_when_it_does_not_exist(tmp_path: Path) -> None:
    note = tmp_path / "2027-01.md"

    replace_generated_block(note, "novo", title="Finanças · 2027-01")

    assert note.read_text(encoding="utf-8") == f"# Finanças · 2027-01\n\n{BEGIN}\nnovo\n{END}\n"


def test_should_refuse_a_broken_block_instead_of_guessing(tmp_path: Path) -> None:
    note = tmp_path / "2026-12.md"
    note.write_text(f"# Dezembro\n{BEGIN}\nsem fim\n", encoding="utf-8")

    with pytest.raises(MarkdownError, match="marcador"):
        replace_generated_block(note, "novo")
    assert note.read_text(encoding="utf-8") == f"# Dezembro\n{BEGIN}\nsem fim\n"
