#!/usr/bin/env python3
"""Verify every tr("...") key in crates/shell/src exists in all crates/core/src/lang/*.txt files."""
import pathlib
import re
import sys


def main() -> int:
    root = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(".")
    shell_src = root / "crates" / "shell" / "src"
    lang_dir = root / "crates" / "core" / "src" / "lang"
    if not shell_src.is_dir() or not lang_dir.is_dir():
        print(f"Error: expected Smooth repository root, got: {root.resolve()}", file=sys.stderr)
        return 2

    keys: set[str] = set()
    for path in shell_src.rglob("*.rs"):
        text = path.read_text("utf-8")
        keys.update(re.findall(r'\btr\("((?:[^"\\]|\\.)+)"\)', text))

    missing: list[tuple[str, str]] = []
    lang_files = sorted(p for p in lang_dir.glob("*.txt") if p.name != "en.txt")
    for lang in lang_files:
        defined = {
            line.split(" = ", 1)[0]
            for line in lang.read_text("utf-8").splitlines()
            if " = " in line and not line.startswith("@")
        }
        for key in sorted(keys):
            if key not in defined:
                missing.append((lang.name, key))

    if missing:
        print(f"Missing {len(missing)} translations (showing first 30):", file=sys.stderr)
        for lang_name, key in missing[:30]:
            print(f"  {lang_name}: {key}", file=sys.stderr)
        return 1

    print(f"OK: verified {len(keys)} tr() keys across {len(lang_files)} language files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
