from __future__ import annotations
from pathlib import Path


def safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    root_r = root.resolve()
    if p != root_r and root_r not in p.parents:
        raise ValueError(f"path escapes project root: {rel}")
    return p


def is_under_docs(root: Path, rel: str) -> bool:
    try:
        p = safe_path(root, rel)
    except ValueError:
        return False
    docs = (root / ".qv-pipeline" / "docs").resolve()
    return p == docs or docs in p.parents
