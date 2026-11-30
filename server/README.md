# server

The backend: it collects the statuses, notices a reporter that has gone
quiet, and serves the interface the app reads. Design:
[docs/design.md](../docs/design.md) (sections 4 to 8).

Python 3.12, Starlette, SQLite, built with uv.

```sh
cd server
uv run fleetpulse-server dev            # made-up reporters, fixed public dev tokens, in memory
uv run fleetpulse-server check --config fleetpulse.example.toml
uv run fleetpulse-server token          # a token, and the hash for the configuration
uv run pytest
```

The real configuration (reporters, checks, token hashes) lives outside this
repository. `fleetpulse.example.toml` is a made-up example. The image is built
from the repository root: `docker build -t fleetpulse-server .`.

`fleetpulse-prober` is the remote prober: it runs on the machine that can reach
a target, fetches its probes from the backend (`GET /v1/probes`) and reports
over `PUT /v1/report` with its own token (`--backend URL --token-file PATH`).
