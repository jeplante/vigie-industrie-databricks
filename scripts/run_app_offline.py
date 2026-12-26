"""Run the App on a recorded snapshot, without Databricks (no SQL warehouse, no chat model).

    python scripts/run_app_offline.py tmp/app_snapshot.json          # opens the App in a browser
    python scripts/run_app_offline.py tmp/app_snapshot.json --check  # headless: both universes and year to date, no exception

Record the snapshot once with ``scripts/record_app_snapshot.py``. The chat answers with its fallback.
"""
import os
from pathlib import Path
import subprocess
import sys

APP = Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"
ENVIRONMENT = {"GOLD_CATALOG": "workspace", "GOLD_SCHEMA": "vigie", "GOLD_TABLE": "gold_observations",
               "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false"}


def main() -> int:
    snapshot = Path(sys.argv[1] if len(sys.argv) > 1 else "tmp/app_snapshot.json").resolve()
    if not snapshot.is_file():
        print(f"snapshot not found: {snapshot} (record it with scripts/record_app_snapshot.py)")
        return 2
    os.environ.update(ENVIRONMENT, VIGIE_OFFLINE_SNAPSHOT=str(snapshot))
    if "--check" not in sys.argv:
        return subprocess.call([sys.executable, "-m", "streamlit", "run", str(APP / "app.py")], cwd=APP)
    sys.path.insert(0, str(APP))
    os.chdir(APP)
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(APP / "app.py"), default_timeout=60)
    app.run()
    life = [error.value for error in app.exception]
    # A fresh App opened on ?base=cumul: the year-to-date comparison.
    app = AppTest.from_file(str(APP / "app.py"), default_timeout=60)
    app.query_params["base"] = "cumul"
    app.run()
    life += [error.value for error in app.exception]
    if not any(str(caption.value).startswith("Cumul T1") for caption in app.caption):
        life.append("the year-to-date comparison was not rendered")
    # A fresh App opened on ?univers=dommages, as a reopened browser tab would be.
    app = AppTest.from_file(str(APP / "app.py"), default_timeout=60)
    app.query_params["univers"] = "dommages"
    app.run()
    pnc = [error.value for error in app.exception]
    shown = " ".join(str(element.value) for element in app.markdown)
    if "Vigie · Assurance de dommages" not in shown:
        pnc.append("the P&C page was not rendered")
    # The same page opened on the year to date.
    app = AppTest.from_file(str(APP / "app.py"), default_timeout=60)
    app.query_params["univers"], app.query_params["base"] = "dommages", "cumul"
    app.run()
    pnc += [error.value for error in app.exception]
    if not any(str(caption.value).startswith("Cumul T1") for caption in app.caption):
        pnc.append("the P&C year-to-date comparison was not rendered")
    if not any("Faits saillants du trimestre" in str(element.value) for element in app.markdown):
        pnc.append("the highlights were not rendered")
    print(f"life exceptions: {life}\nP&C exceptions: {pnc}")
    return 1 if life or pnc else 0


if __name__ == "__main__":
    sys.exit(main())
