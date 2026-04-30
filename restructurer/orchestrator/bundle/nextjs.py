from __future__ import annotations
import json
import re
from pathlib import Path
from .base import BundleModule, find_files, _EXCLUDE_RE

_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts", ".cjs", ".cts"}
_SIG_RE = re.compile(
    r"^export\s+(?:default\s+)?(?:async\s+)?"
    r"(?:function|class|const|let|var|type|interface|enum)\b"
)
_DEP_RE = re.compile(r"""^(?:import|export)\s+.*?\bfrom\s+['"]([^'"]+)['"]""")
_ROUTE_RE = re.compile(r"(page\.[tj]sx?|layout\.[tj]sx?|route\.[tj]s)$")

_CATEGORY_MAP = [
    ("allroutes.txt",     lambda r: re.search(r"/(app|pages)/", r) and re.search(r"\.(page|route|layout)\.", r)),
    ("allcomponents.txt", lambda r: "/components/" in r),
    ("allhooks.txt",      lambda r: "/hooks/" in r),
    ("alllibs.txt",       lambda r: "/lib/" in r or "/libs/" in r or "/utils/" in r or "/helpers/" in r),
]


class NextJsModule(BundleModule):
    name = "nextjs"

    def detect(self, root: Path) -> bool:
        if not (root / "package.json").exists():
            return False
        try:
            pkg = json.loads((root / "package.json").read_text())
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            return "next" in deps
        except Exception:
            return False

    def _src_root(self, root: Path) -> Path:
        for candidate in ("src/app", "src/pages", "src/components"):
            if (root / candidate).exists():
                return root / "src"
        return root

    def run(self, root: Path, out_dir: Path) -> list[str]:
        out_dir.mkdir(parents=True, exist_ok=True)
        src = self._src_root(root)
        files = find_files(src, _EXTENSIONS)
        created = []

        (out_dir / "filemap.txt").write_text(
            "\n".join(p.relative_to(root).as_posix() for p in files)
        )
        created.append("filemap.txt")

        sig_lines = []
        for p in files:
            try:
                for lineno, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    if _SIG_RE.match(line.rstrip()):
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
                    m = _DEP_RE.match(line.strip())
                    if m:
                        dep_lines.append(f"{rel} -> {m.group(1)}")
            except OSError:
                pass
        (out_dir / "deps.txt").write_text("\n".join(sorted(set(dep_lines))))
        created.append("deps.txt")

        route_lines = [p.relative_to(root).as_posix() for p in files if _ROUTE_RE.search(p.name)]
        (out_dir / "routes.txt").write_text("\n".join(sorted(route_lines)))
        created.append("routes.txt")

        categorised: dict[str, list[Path]] = {name: [] for name, _ in _CATEGORY_MAP}
        uncategorised: list[Path] = []
        for p in files:
            rel = p.relative_to(root).as_posix()
            for cat_name, matcher in _CATEGORY_MAP:
                if matcher(rel):
                    categorised[cat_name].append(p)
                    break
            else:
                uncategorised.append(p)

        for cat_name, cat_files in categorised.items():
            if not cat_files:
                continue
            parts = []
            for p in cat_files:
                try:
                    parts.append(f"FILE: {p.relative_to(root).as_posix()}\n{p.read_text(errors='replace')}")
                except OSError:
                    pass
            if parts:
                (out_dir / cat_name).write_text("\n\n".join(parts))
                created.append(cat_name)

        if uncategorised:
            parts = []
            for p in uncategorised:
                try:
                    parts.append(f"FILE: {p.relative_to(root).as_posix()}\n{p.read_text(errors='replace')}")
                except OSError:
                    pass
            if parts:
                (out_dir / "allother.txt").write_text("\n\n".join(parts))
                created.append("allother.txt")

        css_files = find_files(root, {".css"})
        global_css = [
            p for p in css_files
            if not p.name.endswith(".module.css")
            and not _EXCLUDE_RE.search(p.relative_to(root).as_posix())
        ]
        if global_css:
            parts = [f"FILE: {p.relative_to(root).as_posix()}\n{p.read_text(errors='replace')}" for p in global_css]
            (out_dir / "allstyles.txt").write_text("\n\n".join(parts))
            created.append("allstyles.txt")

        bundlerc = root / ".bundlerc"
        if bundlerc.exists():
            _apply_bundlerc(bundlerc, out_dir)

        return created


def _apply_bundlerc(path: Path, out_dir: Path) -> None:
    # Placeholder — extend as needed.
    pass
