from __future__ import annotations

import argparse
from pathlib import Path

import hosttabs


def main(argv: list[str] | None = None) -> int:
    version = f"HostTabs {hosttabs.__version__}"
    parser = argparse.ArgumentParser(prog="hosttabs")
    parser.add_argument("--version", action="version", version=version, help="Sürümü göster")
    parser.add_argument("--self-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.self_test is not None:
        from hosttabs import self_test

        return self_test.run(args.self_test)

    from hosttabs.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
