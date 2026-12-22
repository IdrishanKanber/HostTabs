from __future__ import annotations

import argparse

import termdeck


def main(argv: list[str] | None = None) -> int:
    version = f"TermDeck {termdeck.__version__}"
    parser = argparse.ArgumentParser(prog="termdeck")
    parser.add_argument("--version", action="version", version=version, help="Sürümü göster")
    parser.parse_args(argv)
    from termdeck.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
