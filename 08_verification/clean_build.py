"""Remove only fixed build directories within this checkout; support dry runs."""

import argparse
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    for relative in (
        "04_robot_ws/build", "04_robot_ws/install", "04_robot_ws/log",
        "03_firmware/mcu_base/build", "03_firmware/mcu_base/.pio",
    ):
        target = root / relative
        for part in (target.parent, target):
            if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
                raise SystemExit(f"Refusing linked build path: {relative}")
        if not target.resolve().is_relative_to(root):
            raise SystemExit(f"Refusing path outside checkout: {relative}")
        if target.exists():
            if not target.is_dir():
                raise SystemExit(f"Expected build directory: {relative}")
            print(f"{'Would remove' if args.dry_run else 'Removing'} {relative}")
            if not args.dry_run:
                shutil.rmtree(target)
    print("Clean dry run complete." if args.dry_run else "Build cleanup complete.")


if __name__ == "__main__":
    main()
