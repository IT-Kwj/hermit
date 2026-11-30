#!/usr/bin/env python3
"""Reapply Hermit's Tears of the Kingdom 1.4.3 cheat switches to a MacNativeGames checkout."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "totk-cheats"
PATCH = SOURCE / "runtime.patch"
FILES = ("cheats_v143.c", "cheats_v143.h", "cheats_v143_data.h")


def git(engine: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(engine), *args], capture_output=True, text=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("engine", type=Path)
    ap.add_argument("--revert", action="store_true", help="remove the tracked patch and generated cheat files")
    a = ap.parse_args()
    engine = a.engine.resolve()
    runtime = engine / "games/totk/runtime"
    if not (engine / "build_app.py").is_file() or not runtime.is_dir():
        sys.exit(f"{engine}: not a MacNativeGames checkout with games/totk")

    special = (engine / "games/totk/runtime/game_version.h").read_text(errors="replace")
    if not a.revert and "#define TOTK_SPECIAL_PRIVATE_UI 1" in special and all((runtime / n).is_file() for n in FILES):
        print("Tears of the Kingdom cheat patch already applied (special build)")
        return

    reverse = git(engine, "apply", "--reverse", "--check", str(PATCH))
    forward = git(engine, "apply", "--check", str(PATCH))
    if a.revert:
        if reverse.returncode == 0:
            r = git(engine, "apply", "--reverse", str(PATCH))
            if r.returncode:
                sys.exit(r.stderr.strip() or r.stdout.strip())
        for name in FILES:
            (runtime / name).unlink(missing_ok=True)
        print("Tears of the Kingdom cheat patch removed")
        return

    for name in FILES:
        shutil.copy2(SOURCE / name, runtime / name)
    if reverse.returncode == 0:
        print("Tears of the Kingdom cheat patch already applied")
        return
    if forward.returncode != 0:
        sys.exit("Tears of the Kingdom cheat patch does not apply cleanly:\n" + forward.stderr.strip())
    r = git(engine, "apply", str(PATCH))
    if r.returncode:
        sys.exit(r.stderr.strip() or r.stdout.strip())
    print("Tears of the Kingdom cheat patch applied")


if __name__ == "__main__":
    main()
