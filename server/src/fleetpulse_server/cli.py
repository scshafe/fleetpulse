"""`fleetpulse-server`: serve, validate a configuration, mint a token."""

from __future__ import annotations

import argparse
import secrets
import sys

from .api import digest
from .config import ConfigError, load


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="fleetpulse-server")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="run the server")
    serve.add_argument("--config", required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    check = sub.add_parser("check", help="validate a configuration file and exit")
    check.add_argument("--config", required=True)
    sub.add_parser("token", help="make a token and the hash that goes in the configuration")
    dev = sub.add_parser("dev", help="run with made-up reporters and fixed tokens (never for production)")
    dev.add_argument("--port", type=int, default=8080)
    dev.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)

    if args.cmd == "token":
        token = secrets.token_urlsafe(32)
        print(f"token  (give it to the holder, once): {token}")
        print(f"sha256 (goes in the configuration):    {digest(token)}")
        return 0
    try:
        if args.cmd == "dev":
            from .dev import dev_config
            config = dev_config()
        else:
            config = load(args.config)
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 2
    if args.cmd == "check":
        print(f"ok: {len(config.reporters)} reporters, {sum(len(r.checks) for r in config.reporters.values())} checks")
        return 0

    import logging

    import uvicorn

    from .runtime import build
    logging.basicConfig(level=logging.INFO)
    if args.cmd == "dev":
        from .dev import make_dev
        _, app = make_dev(config)
    else:
        _, app, _ = build(config)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
