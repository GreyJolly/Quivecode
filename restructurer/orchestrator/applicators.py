from __future__ import annotations
from pathlib import Path
from .paths import safe_path, is_under_docs


def apply_docs(root: Path, docs: dict[str, str]) -> list[str]:
    written = []
    for rel, content in docs.items():
        if not is_under_docs(root, rel):
            raise ValueError(f"docs entry outside docs/: {rel}")
        out = safe_path(root, rel)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content)
        written.append(rel)
    return written


def apply_doc_patches(root: Path, patches: list[dict]) -> tuple[list[str], list[str]]:
    applied, rejections = [], []
    for i, patch in enumerate(patches):
        try:
            path_str = patch.get("path", "")
            if not is_under_docs(root, path_str):
                raise ValueError(f"Patch path outside docs/: {path_str}")
            file_path = safe_path(root, path_str)
            if not file_path.exists():
                raise ValueError(f"File does not exist: {path_str}")

            content = file_path.read_text()
            for op in patch.get("patch") or []:
                op_type = op.get("type")
                if op_type == "replace_section":
                    content = _replace_section(content, op["section_heading"], op["content"])
                elif op_type == "append":
                    content = content + op.get("content", "")
                else:
                    raise ValueError(f"Unknown patch op: {op_type}")

            if not content.strip():
                raise ValueError("Patch would result in empty file")
            file_path.write_text(content)
            applied.append(f"patched {path_str} ({len(patch.get('patch', []))} operations)")
        except Exception as e:
            rejections.append(f"docs_patch[{i}] {patch.get('path', '?')} -> REJECTED: {e}")
    return applied, rejections


def _replace_section(content: str, heading: str, new_content: str) -> str:
    if not heading:
        raise ValueError("section_heading is required for replace_section")
    level = len(heading) - len(heading.lstrip("#"))
    if level == 0:
        raise ValueError(f"Invalid heading format: {heading}")
    heading_text = heading.lstrip("#").strip()

    lines = content.splitlines()
    start = next(
        (i for i, ln in enumerate(lines)
         if ln.strip().lstrip("#").strip() == heading_text
         and len(ln.strip()) - len(ln.strip().lstrip("#")) == level),
        None,
    )
    if start is None:
        return content.rstrip() + f"\n\n{heading}\n{new_content}\n"

    end = next(
        (i for i in range(start + 1, len(lines))
         if lines[i].strip().startswith("#")
         and len(lines[i].strip()) - len(lines[i].strip().lstrip("#")) <= level),
        len(lines),
    )
    return "\n".join(lines[:start] + [heading] + new_content.splitlines() + lines[end:])


def apply_code_changes(
    root: Path, changes: list[dict], phase: str
) -> tuple[list[str], list[str]]:
    applied, rejections = [], []
    log_path =  root / ".qv-pipeline" / "code_changes.log"
    log_path.parent.mkdir(exist_ok=True)

    for i, ch in enumerate(changes):
        try:
            action = ch.get("action")
            if action == "write":
                rel = ch["path"]
                if is_under_docs(root, rel):
                    raise ValueError(f"write path is under docs/: {rel}")
                p = safe_path(root, rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(ch["content"])
                desc = f"write {rel}"
            elif action == "delete":
                rel = ch["path"]
                if is_under_docs(root, rel):
                    raise ValueError(f"delete path is under docs/: {rel}")
                p = safe_path(root, rel)
                if not p.exists():
                    raise ValueError(f"delete target does not exist: {rel}")
                if p.is_dir():
                    raise ValueError(f"refusing to delete directory: {rel}")
                p.unlink()
                desc = f"delete {rel}"
            elif action == "rename":
                src_rel, dst_rel = ch["from"], ch["to"]
                if is_under_docs(root, src_rel) or is_under_docs(root, dst_rel):
                    raise ValueError(f"rename involves docs/ path")
                src = safe_path(root, src_rel)
                dst = safe_path(root, dst_rel)
                if not src.exists():
                    raise ValueError(f"rename source does not exist: {src_rel}")
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
                desc = f"rename {src_rel} -> {dst_rel}"
            else:
                raise ValueError(f"unknown action: {action!r}")

            applied.append(desc)
            with log_path.open("a") as f:
                f.write(f"{phase}\t{desc}\n")
        except Exception as e:
            rejections.append(f"[{i}] {ch} -> REJECTED: {e}")
    return applied, rejections
