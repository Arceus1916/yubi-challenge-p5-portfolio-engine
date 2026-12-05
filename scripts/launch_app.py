"""Single-command full-stack launcher: DB init, 50x24m eval, UI build, and API/UI server."""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn
from scripts.run_simulation import run_end_to_end_evaluation
from sqlalchemy import select
from src.core.config import get_settings
from src.core.constants import SimulationStatus
from src.core.logging import configure_logging
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.simulation import Simulation
from src.persistence.session import dispose_engine, get_engine, get_session_factory


def _ensure_frontend_built(rebuild: bool = False) -> None:
    frontend_dir = Path("frontend")
    index_file = frontend_dir / "dist" / "index.html"
    if index_file.is_file() and not rebuild:
        return
    npm_exe = shutil.which("npm")
    if npm_exe is None:
        print(
            "WARNING: 'npm' not found on PATH; cannot build frontend/dist automatically.",
            file=sys.stderr,
        )
        return
    if not (frontend_dir / "node_modules").is_dir():
        print("[launch_app] Installing frontend dependencies (npm install)...")
        subprocess.run([npm_exe, "install", "--save-exact"], cwd=frontend_dir, check=True)
    print("[launch_app] Building production React UI (npm run build)...")
    subprocess.run([npm_exe, "run", "build"], cwd=frontend_dir, check=True)


def _has_completed_simulation() -> bool:
    session_factory = get_session_factory()
    try:
        with session_factory() as db:
            sim = db.scalar(
                select(Simulation).where(Simulation.status == SimulationStatus.COMPLETED.value)
            )
            return sim is not None
    finally:
        dispose_engine()


def _open_browser_when_ready(url: str) -> None:
    health_url = url.rsplit("/dashboard", 1)[0] + "/api/v1/health"
    for _ in range(40):
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.25)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run 50-client 24-month evaluation and launch full-stack API + UI."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--fresh", action="store_true", help="Force a fresh 50x24m simulation run.")
    parser.add_argument(
        "--skip-sim", action="store_true", help="Skip simulation if already seeded."
    )
    parser.add_argument("--rebuild-ui", action="store_true", help="Force rebuild of frontend/dist.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser window.")
    args = parser.parse_args()

    if "DATABASE_URL" not in os.environ or not os.environ["DATABASE_URL"].strip():
        os.environ["DATABASE_URL"] = "sqlite:///local_eval.db"
    os.environ.setdefault("AUTO_CREATE_SCHEMA", "true")
    get_settings.cache_clear()
    settings = get_settings()
    configure_logging(settings.log_level)

    if os.environ.get("AUTO_CREATE_SCHEMA", "false").lower() == "true":
        Base.metadata.create_all(get_engine())
        dispose_engine()

    if not args.skip_sim and (args.fresh or not _has_completed_simulation()):
        print("[launch_app] Running 50-client x 24-month autonomous simulation...")
        summary = run_end_to_end_evaluation()
        print(
            f"[launch_app] Simulation {summary['status']} in {summary['total_elapsed_seconds']}s | "
            f"Orders: {summary['orders_executed']} | Confirmed Breaches: "
            f"{summary['compliance_summary']['confirmed_breaches']} | Reconciled: "
            f"{summary['all_accounts_reconciled']}"
        )
    else:
        print("[launch_app] Existing completed simulation detected; starting server immediately.")

    _ensure_frontend_built(rebuild=args.rebuild_ui)

    dashboard_url = f"http://{args.host}:{args.port}/dashboard"
    print(f"[launch_app] Command Center UI + API ready at: {dashboard_url}")
    print(f"[launch_app] OpenAPI Docs available at: http://{args.host}:{args.port}/docs")

    if not args.no_browser:
        threading.Thread(
            target=_open_browser_when_ready, args=(dashboard_url,), daemon=True
        ).start()

    uvicorn.run("src.main:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
