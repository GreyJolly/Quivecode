from __future__ import annotations
import re
from abc import ABC, abstractmethod
from pathlib import Path

EXCLUDE_DIRS = {
    ".git", "node_modules", ".next", ".turbo", "dist", "build", "out",
    ".cache", "coverage", ".storybook", "public", "__pycache__", ".venv",
    ".mypy_cache", ".pytest_cache",
}

_EXCLUDE_RE = re.compile(
    r"(?:^|/)" + r"(?:" + "|".join(re.escape(d) for d in EXCLUDE_DIRS) + r")(?:/|$)"
)


def find_files(root: Path, extensions: set[str]) -> list[Path]:
    results = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if _EXCLUDE_RE.search(rel):
            continue
        if p.suffix in extensions:
            results.append(p)
    return results


class BundleModule(ABC):
    name: str = "base"

    @abstractmethod
    def detect(self, root: Path) -> bool: ...

    @abstractmethod
    def run(self, root: Path, out_dir: Path) -> list[str]: ...
