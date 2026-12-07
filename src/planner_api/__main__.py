"""``python -m planner_api``: run the web planner on localhost and open it.

The frontend is built and served by the same server, so what runs is
always the current source. With ``--dev`` the server runs the API alone and
Vite serves the frontend with hot reload, proxying ``/api`` to it.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from cadastral_lookup.lookups import DEFAULT_DATABASE, LookupDatabase
from planner_api.app import create_app
from planner_api.lookup import CadastralLookup
from planner_api.store import DEFAULT_DIRECTORY, PlanStore

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
_HOST = "127.0.0.1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the web irrigation planner on localhost.")
    parser.add_argument("--port", type=int, default=8000, help="API port (default: 8000)")
    parser.add_argument("--dev", action="store_true", help="run Vite with hot reload and an API proxy")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument(
        "--plans", type=Path, default=DEFAULT_DIRECTORY, help=f"plan files (default: {DEFAULT_DIRECTORY})"
    )
    parser.add_argument(
        "--lookups-db",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"where lookups are recorded (default: {DEFAULT_DATABASE})",
    )
    args = parser.parse_args(argv)

    npm = shutil.which("npm")
    if npm is None:
        print("error: npm is needed to build the frontend; install Node.js", file=sys.stderr)
        return 1
    if not (FRONTEND / "node_modules").is_dir():
        subprocess.run([npm, "install"], cwd=FRONTEND, check=True)

    lookup = CadastralLookup(LookupDatabase(args.lookups_db))
    store = PlanStore(args.plans)
    if args.dev:
        vite = subprocess.Popen(
            [npm, "run", "dev", "--", *(() if args.no_browser else ("--open",))],
            cwd=FRONTEND,
            env={**os.environ, "PLANNER_API_PORT": str(args.port)},
        )
        try:
            uvicorn.run(create_app(store=store, lookup=lookup), host=_HOST, port=args.port)
        finally:
            vite.terminate()
        return 0

    subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
    if not args.no_browser:
        _open_when_listening(_HOST, args.port)
    app = create_app(store=store, lookup=lookup, frontend=FRONTEND / "dist")
    uvicorn.run(app, host=_HOST, port=args.port)
    return 0


def _open_when_listening(host: str, port: int, *, timeout_s: float = 30.0) -> None:
    """Open the browser once the server accepts connections."""

    def wait_and_open() -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                socket.create_connection((host, port), timeout=0.5).close()
            except OSError:
                time.sleep(0.2)
                continue
            webbrowser.open(f"http://{host}:{port}/")
            return

    threading.Thread(target=wait_and_open, daemon=True).start()


if __name__ == "__main__":
    raise SystemExit(main())
