from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Sequence

from enterpipelite.core.exceptions import SecurityConfigurationError

from .auth.api_key import api_key_digest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m enterpipelite.security")
    subparsers = parser.add_subparsers(dest="command", required=True)
    hash_parser = subparsers.add_parser(
        "hash-api-key", help="Hash an API key for consumer-store configuration"
    )
    hash_parser.add_argument("--pepper-env", required=True)
    hash_parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read the API key from standard input instead of a hidden terminal prompt",
    )
    args = parser.parse_args(argv)

    if args.command != "hash-api-key":  # pragma: no cover - argparse enforces this
        parser.error("unknown command")
    raw_key = sys.stdin.readline().rstrip("\r\n") if args.stdin else getpass.getpass("API key: ")
    try:
        digest = api_key_digest(raw_key, pepper_env=str(args.pepper_env))
    except (SecurityConfigurationError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(digest)
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess usage
    raise SystemExit(main())
