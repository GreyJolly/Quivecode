from __future__ import annotations
from pathlib import Path

from .base import BundleModule, find_files, _EXCLUDE_RE  # noqa: F401  (re-exported for submodules)
from .generic_jsts import GenericJsTsModule
from .nextjs import NextJsModule
from .python_ import PythonModule

BUNDLE_MODULES: list[BundleModule] = [
    NextJsModule(),       # more specific — checked first
    GenericJsTsModule(),
    PythonModule(),
]


def detect_and_run_bundle(
    root: Path, out_dir: Path, force_module: str | None = None
) -> None:
    modules = BUNDLE_MODULES
    if force_module:
        modules = [m for m in BUNDLE_MODULES if m.name == force_module]
        if not modules:
            available = ", ".join(m.name for m in BUNDLE_MODULES)
            print(f"[bundle] unknown module: {force_module}. Available: {available}")
            return

    for module in modules:
        if module.detect(root):
            print(f"[bundle] detected framework: {module.name}")
            for f in module.run(root, out_dir):
                size = (out_dir / f).stat().st_size
                print(f"  [bundle] {f} ({size:,} bytes)")
            return

    print("[bundle] no matching module detected — skipping precomputed files.")
