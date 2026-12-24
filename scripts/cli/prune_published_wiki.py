"""Drop audit-only files from a built wiki before it is published (see d2lib.wiki.published_files)."""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from d2lib.wiki.published_files import prune_audit_files  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site_dir", nargs="?", default=os.path.join("output", "wiki"))
    args = parser.parse_args()
    removed = prune_audit_files(args.site_dir)
    print(f"Pruned {len(removed)} audit-only file(s) from {args.site_dir}")


if __name__ == "__main__":
    main()
