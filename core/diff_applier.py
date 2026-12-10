from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class EditResult:
    file_path: str
    mode: str
    applied: bool
    message: str


def _resolve_safe(project_dir: Path, rel_path: str) -> Path:
    cleaned = rel_path.strip().replace("\\", "/")
    if cleaned.startswith("a/") or cleaned.startswith("b/"):
        cleaned = cleaned[2:]
    root = project_dir.resolve()
    target = (root / cleaned).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Path escapes project root: {rel_path}")
    return target


def _extract_file_hint(line: str) -> str | None:
    s = line.strip()
    if not s or s.startswith(("<<<<<<<", "=======", ">>>>>>>")):
        return None
    if s.startswith("diff --git "):
        parts = s.split()
        if len(parts) >= 4:
            b_path = parts[3]
            return b_path[2:] if b_path.startswith("b/") else b_path
    file_hint_re = re.compile(
        r"^(?:```[a-zA-Z0-9_-]*:([^\s`]+)|(?:File|Path|Target):\s*`?([^\s`]+)`?)\s*$",
        re.IGNORECASE,
    )
    m = file_hint_re.match(s)
    if m:
        return (m.group(1) or m.group(2)).strip()

    cleaned = re.sub(r"^[#>*\-\s]+", "", s).strip("`*")
    if re.match(r"^[A-Za-z0-9_./\\ -]+\.(?:py|md|json|yaml|yml|toml|txt|ps1|sh)$", cleaned):
        return cleaned.strip().replace("\\", "/")
    return None


def parse_search_replace_blocks(text: str) -> list[tuple[str, str, str]]:
    """
    Supports 'File: path/to/file.py', ```lang:path/to/file.py, or path headers
    before each <<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE block.
    Returns list of (rel_file_path, search_text, replace_text).
    """
    cleaned_text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    lines = cleaned_text.splitlines()
    blocks: list[tuple[str, str, str]] = []
    current_file: str | None = None
    i = 0

    while i < len(lines):
        line = lines[i].strip()
        hint = _extract_file_hint(line)
        if hint:
            current_file = hint

        if line == "<<<<<<< SEARCH":
            if not current_file:
                for back in range(max(0, i - 20), i):
                    back_hint = _extract_file_hint(lines[back])
                    if back_hint:
                        current_file = back_hint
                        break
            if not current_file:
                raise ValueError("Found <<<<<<< SEARCH block without preceding file path.")
            i += 1
            search_lines: list[str] = []
            while i < len(lines) and lines[i].strip() != "=======":
                search_lines.append(lines[i])
                i += 1
            if i >= len(lines) or lines[i].strip() != "=======":
                raise ValueError(f"Missing ======= separator in SEARCH/REPLACE for {current_file}")
            i += 1
            replace_lines: list[str] = []
            while i < len(lines) and lines[i].strip() != ">>>>>>> REPLACE":
                replace_lines.append(lines[i])
                i += 1
            if i >= len(lines) or lines[i].strip() != ">>>>>>> REPLACE":
                raise ValueError(f"Missing >>>>>>> REPLACE marker for {current_file}")

            blocks.append(
                (
                    current_file,
                    "\n".join(search_lines),
                    "\n".join(replace_lines),
                )
            )
        i += 1

    return blocks


def apply_search_replace(
    project_dir: Path,
    text: str,
    dry_run: bool = False,
) -> list[EditResult]:
    blocks = parse_search_replace_blocks(text)
    if not blocks:
        raise ValueError("No valid SEARCH/REPLACE blocks found.")

    results: list[EditResult] = []
    for rel_file, search_str, replace_str in blocks:
        target = _resolve_safe(project_dir, rel_file)
        if not target.exists():
            if search_str == "":
                if not dry_run:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(replace_str + ("\n" if replace_str and not replace_str.endswith("\n") else ""), encoding="utf-8")
                results.append(EditResult(rel_file, "search_replace_create", True, "Created new file"))
                continue
            raise ValueError(f"Target file does not exist for SEARCH/REPLACE: {rel_file}")

        original = target.read_text(encoding="utf-8")
        count = original.count(search_str)
        if count == 0:
            raise ValueError(f"SEARCH block not found in {rel_file}")
        if count > 1:
            raise ValueError(f"SEARCH block is ambiguous ({count} matches) in {rel_file}")

        updated = original.replace(search_str, replace_str, 1)
        if not dry_run:
            target.write_text(updated, encoding="utf-8")
        results.append(EditResult(rel_file, "search_replace", True, "Applied 1 replacement"))

    return results


def apply_unified_diff(
    project_dir: Path,
    diff_text: str,
    dry_run: bool = False,
) -> list[EditResult]:
    lines = diff_text.splitlines()
    file_hunks: list[tuple[str, list[list[str]]]] = []
    current_file: str | None = None
    current_hunk: list[str] | None = None
    hunks_for_file: list[list[str]] = []

    def flush_hunk() -> None:
        nonlocal current_hunk
        if current_hunk is not None:
            hunks_for_file.append(current_hunk)
            current_hunk = None

    def flush_file() -> None:
        nonlocal current_file, hunks_for_file
        flush_hunk()
        if current_file is not None and hunks_for_file:
            file_hunks.append((current_file, hunks_for_file))
        current_file = None
        hunks_for_file = []

    for line in lines:
        if line.startswith("--- "):
            flush_file()
        elif line.startswith("+++ "):
            flush_hunk()
            raw_path = line[4:].strip().split("\t")[0]
            if raw_path != "/dev/null":
                current_file = raw_path
        elif line.startswith("@@ "):
            flush_hunk()
            current_hunk = []
        elif current_hunk is not None and (
            line.startswith(" ") or line.startswith("+") or line.startswith("-") or line == "\\ No newline at end of file"
        ):
            current_hunk.append(line)

    flush_file()
    if not file_hunks:
        raise ValueError("No valid unified diff hunks found.")

    results: list[EditResult] = []
    for rel_file, hunks in file_hunks:
        target = _resolve_safe(project_dir, rel_file)
        if not target.exists():
            new_file_lines: list[str] = []
            for hunk in hunks:
                added_only = [ln[1:] for ln in hunk if ln.startswith("+")]
                removed_or_ctx = [ln[1:] for ln in hunk if ln.startswith(" ") or ln.startswith("-")]
                if removed_or_ctx and not added_only:
                    raise ValueError(f"Target file does not exist for diff: {rel_file}")
                new_file_lines.extend(added_only)
            final_text = "\n".join(new_file_lines) + ("\n" if new_file_lines else "")
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(final_text, encoding="utf-8")
            results.append(EditResult(rel_file, "unified_diff_new", True, f"Created file ({len(hunks)} hunk(s))"))
            continue

        src_lines = target.read_text(encoding="utf-8").splitlines()
        out_lines: list[str] = []
        cursor = 0

        for hunk in hunks:
            old_slice = [ln[1:] for ln in hunk if ln.startswith(" ") or ln.startswith("-")]
            new_slice = [ln[1:] for ln in hunk if ln.startswith(" ") or ln.startswith("+")]

            found_idx = -1
            window_len = len(old_slice)
            for idx in range(cursor, len(src_lines) - window_len + 1):
                if src_lines[idx : idx + window_len] == old_slice:
                    found_idx = idx
                    break

            if found_idx == -1:
                raise ValueError(f"Failed to match unified diff hunk in {rel_file}")

            out_lines.extend(src_lines[cursor:found_idx])
            out_lines.extend(new_slice)
            cursor = found_idx + window_len

        out_lines.extend(src_lines[cursor:])
        final_text = "\n".join(out_lines) + ("\n" if out_lines else "")
        if not dry_run:
            target.write_text(final_text, encoding="utf-8")
        results.append(EditResult(rel_file, "unified_diff", True, f"Applied {len(hunks)} hunk(s)"))

    return results


def apply_patch_text(project_dir: Path, patch_text: str, dry_run: bool = False) -> list[EditResult]:
    if "<<<<<<< SEARCH" in patch_text:
        return apply_search_replace(project_dir, patch_text, dry_run=dry_run)
    if "@@ " in patch_text and ("--- " in patch_text or "+++" in patch_text):
        return apply_unified_diff(project_dir, patch_text, dry_run=dry_run)
    raise ValueError("Unrecognized patch format. Expected SEARCH/REPLACE or unified diff.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply SEARCH/REPLACE or unified diff inside a project.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("patch_file", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    patch_content = args.patch_file.read_text(encoding="utf-8")
    res = apply_patch_text(args.project_dir, patch_content, dry_run=args.dry_run)
    for item in res:
        print(f"[{item.mode}] {item.file_path}: {item.message} (dry_run={args.dry_run})")


if __name__ == "__main__":
    main()