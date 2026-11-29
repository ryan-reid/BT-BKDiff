"""Run one shard of the discovered unittest modules."""

import argparse
import unittest
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=int)
    parser.add_argument("count", type=int)
    args = parser.parse_args()
    if not 0 <= args.index < args.count:
        parser.error("index must be between zero and count minus one")

    modules = list(unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent)))
    suite = unittest.TestSuite(modules[args.index::args.count])
    raise SystemExit(not unittest.TextTestRunner().run(suite).wasSuccessful())


if __name__ == "__main__":
    main()
