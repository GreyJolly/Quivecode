from __future__ import annotations
import re
from pathlib import Path
from .base import BundleModule, find_files

_SIG_RE = re.compile(r"^(?:def |class |async def )\w")
_IMP_RE = re.compile(r"^(?:import|from)\s+(\S+)")


class PythonModule(BundleModule):
    name = "python"

    def detect(self, root: Path) -> bool:
        return any(root.glob("*.py")) or (root / "pyproject.toml").exists()

    def run(self, root: Path, out_dir: Path) -> list[str]:
        out_dir.mkdir(parents=True, exist_ok=True)
        files = find_files(root, {".py"})
        created = []

        (out_dir / "filemap.txt").write_text(
            "\n".join(p.relative_to(root).as_posix() for p in files)
        )
        created.append("filemap.txt")

        sig_lines = []
        for p in files:
            try:
                for lineno, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    if _SIG_RE.match(line):
                        sig_lines.append(f"{p.relative_to(root).as_posix()}:{lineno}: {line.rstrip()}")
            except OSError:
                pass
        (out_dir / "signatures.txt").write_text("\n".join(sig_lines))
        created.append("signatures.txt")

        dep_lines = []
        for p in files:
            rel = p.relative_to(root).as_posix()
            try:
                for line in p.read_text(errors="replace").splitlines():
                    m = _IMP_RE.match(line.strip())
                    if m:
                        dep_lines.append(f"{rel} -> {m.group(1)}")
            except OSError:
                pass
        (out_dir / "deps.txt").write_text("\n".join(sorted(set(dep_lines))))
        created.append("deps.txt")

        return created
