from __future__ import annotations

import argparse
import ast
from pathlib import Path

DEFAULT_EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
}


def _format_arg(arg: ast.arg) -> str:
    ann = ast.unparse(arg.annotation) if arg.annotation else ""
    return f"{arg.arg}: {ann}" if ann else arg.arg


def _format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = node.args
    parts: list[str] = []

    pos_args = args.posonlyargs + args.args
    defaults = [None] * (len(pos_args) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(pos_args, defaults):
        if arg.arg == "self" or arg.arg == "cls":
            continue
        rendered = _format_arg(arg)
        if default is not None:
            rendered += f"={ast.unparse(default)}"
        parts.append(rendered)

    if args.vararg:
        parts.append(f"*{_format_arg(args.vararg)}")
    elif args.kwonlyargs:
        parts.append("*")

    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        rendered = _format_arg(arg)
        if default is not None:
            rendered += f"={ast.unparse(default)}"
        parts.append(rendered)

    if args.kwarg:
        parts.append(f"**{_format_arg(args.kwarg)}")

    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{prefix}{node.name}({', '.join(parts)}){ret}"


def extract_file_map(file_path: Path, base_dir: Path, include_docstrings: bool = False) -> str:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    rel = file_path.relative_to(base_dir).as_posix()

    lines: list[str] = [f"FILE: {rel}"]
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines.append(f"  {_format_signature(node)} [L{node.lineno}]")
            if include_docstrings:
                doc = ast.get_docstring(node)
                if doc:
                    first_line = doc.strip().splitlines()[0]
                    lines.append(f"    doc: {first_line}")
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            base_part = f"({bases})" if bases else ""
            lines.append(f"  class {node.name}{base_part} [L{node.lineno}]")
            if include_docstrings:
                doc = ast.get_docstring(node)
                if doc:
                    first_line = doc.strip().splitlines()[0]
                    lines.append(f"    doc: {first_line}")
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    lines.append(f"    {_format_signature(item)} [L{item.lineno}]")

    if len(lines) == 1:
        lines.append("  (no top-level classes or functions)")
    return "\n".join(lines)


def build_repo_map(
    target_dir: Path,
    exclude_dirs: set[str] | None = None,
    include_docstrings: bool = False,
    max_files: int = 200,
) -> str:
    target_dir = target_dir.resolve()
    excluded = set(DEFAULT_EXCLUDE_DIRS)
    if exclude_dirs:
        excluded.update(exclude_dirs)

    py_files: list[Path] = []
    for path in sorted(target_dir.rglob("*.py")):
        if any(part in excluded for part in path.parts):
            continue
        py_files.append(path)
        if len(py_files) >= max_files:
            break

    if not py_files:
        return f"REPO MAP ({target_dir.name}): no Python files found."

    sections = [f"REPO MAP ({target_dir.name}, files={len(py_files)}):"]
    for py_file in py_files:
        try:
            sections.append(extract_file_map(py_file, target_dir, include_docstrings=include_docstrings))
        except SyntaxError as exc:
            rel = py_file.relative_to(target_dir).as_posix()
            sections.append(f"FILE: {rel}\n  [SyntaxError line {exc.lineno}: {exc.msg}]")
    return "\n".join(sections)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a compact AST map of a Python repository.")
    parser.add_argument("path", type=Path, help="Target directory (e.g. C:\\Projects\\RelayForge\\core)")
    parser.add_argument("--docstrings", action="store_true", help="Include first line of docstrings")
    parser.add_argument("--max-files", type=int, default=200, help="Max Python files to scan")
    args = parser.parse_args()
    print(build_repo_map(args.path, include_docstrings=args.docstrings, max_files=args.max_files))


if __name__ == "__main__":
    main()