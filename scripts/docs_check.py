"""Verify docs/08-code-tour.md references real paths and symbols, plus doc rules."""

from __future__ import annotations

import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
CODE_TOUR = DOCS_DIR / "08-code-tour.md"

LONG_DOCS_EXEMPT = {
    "03-design-decisions.md",
    "04-data-model.md",
}

PATH_PATTERN = re.compile(r"`((?:backend|worker|frontend|scripts|eval|data)/[A-Za-z0-9_./-]+)`")
SYMBOL_IN_FILE_PATTERN = re.compile(
    r"`((?:backend|worker|scripts|eval)/[A-Za-z0-9_./-]+\.py)`[^`\n]*`([A-Za-z_][A-Za-z0-9_]*)\(\)`"
)


def collect_defined_names(py_path: pathlib.Path) -> set[str]:
    """Return top-level and class-level function/class names defined in py_path."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def check_docs() -> list[str]:
    """Validate word limits, Self-check sections, and code-tour path/symbol accuracy."""
    errors: list[str] = []

    for md_file in sorted(DOCS_DIR.glob("*.md")):
        text = md_file.read_text(encoding="utf-8")
        word_count = len(text.split())
        if md_file.name not in LONG_DOCS_EXEMPT and word_count > 1500:
            errors.append(f"{md_file.name}: {word_count} words exceeds 1,500-word limit")
        if "## Self-check" not in text:
            errors.append(f"{md_file.name}: missing '## Self-check' section")

    if CODE_TOUR.exists():
        tour_text = CODE_TOUR.read_text(encoding="utf-8")
        for match in PATH_PATTERN.finditer(tour_text):
            rel_path = match.group(1).rstrip("/")
            if not (ROOT / rel_path).exists():
                errors.append(f"docs/08-code-tour.md: referenced path does not exist: {rel_path}")

        for match in SYMBOL_IN_FILE_PATTERN.finditer(tour_text):
            rel_file, symbol = match.group(1), match.group(2)
            full_path = ROOT / rel_file
            if full_path.exists():
                defined = collect_defined_names(full_path)
                if symbol not in defined:
                    errors.append(
                        f"docs/08-code-tour.md: symbol '{symbol}' not found in {rel_file}"
                    )

    return errors


def main() -> int:
    errors = check_docs()
    if errors:
        print("docs-check FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("docs-check PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
