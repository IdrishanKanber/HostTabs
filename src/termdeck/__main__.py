from __future__ import annotations

import argparse
from pathlib import Path

import termdeck


def main(argv: list[str] | None = None) -> int:
    version = f"TermDeck {termdeck.__version__}"
    parser = argparse.ArgumentParser(prog="termdeck")
    parser.add_argument("--version", action="version", version=version, help="Sürümü göster")
    parser.add_argument("--self-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.self_test is not None:
        from termdeck import self_test

        return self_test.run(args.self_test)

    from termdeck.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
