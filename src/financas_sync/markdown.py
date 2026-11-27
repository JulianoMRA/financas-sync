from pathlib import Path

BEGIN = "<!-- financas:inicio (gerado pelo financas-sync; não edite aqui dentro) -->"
END = "<!-- financas:fim -->"


class MarkdownError(RuntimeError):
    pass


def replace_generated_block(path: Path, content: str, title: str | None = None) -> None:
    """Rewrites only what sits between the markers, so notes written by hand around it stay untouched."""
    block = [BEGIN, *content.strip("\n").split("\n"), END]
    if not path.exists():
        heading = [f"# {title}", ""] if title else []
        path.write_text("\n".join([*heading, *block]) + "\n", encoding="utf-8")
        return
    lines = path.read_text(encoding="utf-8").split("\n")
    starts = [index for index, line in enumerate(lines) if line.strip() == BEGIN]
    ends = [index for index, line in enumerate(lines) if line.strip() == END]
    if len(starts) > 1 or len(ends) > 1 or len(starts) != len(ends) or (starts and ends[0] < starts[0]):
        raise MarkdownError(f"{path.name}: marcador do financas-sync quebrado ou repetido. Conserte à mão antes de gravar.")
    if starts:
        lines[starts[0] : ends[0] + 1] = block
    else:
        position = insertion_point(lines)
        lines[position:position] = [*block, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def insertion_point(lines: list[str]) -> int:
    """Right after the first heading (and the blank line under it), or at the top after the frontmatter."""
    heading = next((index for index, line in enumerate(lines) if line.startswith("# ")), None)
    if heading is not None:
        return heading + 2 if heading + 1 < len(lines) and lines[heading + 1].strip() == "" else heading + 1
    if lines and lines[0].strip() == "---":
        closing = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
        if closing is not None:
            return closing + 1
    return 0
