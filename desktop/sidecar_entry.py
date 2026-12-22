from __future__ import annotations

import argparse
import os
from pathlib import Path

import uvicorn

from graphrag_analyzer.web.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="GraphRAG Desktop sidecar server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    parser.add_argument("--port", type=int, default=18010, help="Bind port")
    parser.add_argument("--repo", default="", help="Initial repository path")
    args = parser.parse_args()

    os.environ.setdefault("GRAPHRAG_CLOUD_MODE", "0")

    home_ws = Path.home() / ".graphrag_desktop"
    home_ws.mkdir(parents=True, exist_ok=True)
    repo_path = Path(args.repo).resolve() if args.repo else home_ws

    app = create_app(
        repo_path=repo_path,
        db_path=home_ws / "index.db",
        workspaces_dir=home_ws / "workspaces",
        default_provider="hash",
        cloud_mode=False,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
