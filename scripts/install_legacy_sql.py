#!/usr/bin/env python3
"""Install Ubuntu/WSL prerequisites and import private Bench configuration."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

def run(*args):
    subprocess.run([str(x) for x in args], check=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, help="Private MIS configuration package directory")
    parser.add_argument("--skip-packages", action="store_true", help="Use already installed prerequisites")
    args = parser.parse_args()
    if os.geteuid() == 0:
        sys.exit("Run as the Bench Linux user, not root.")
    app = Path(__file__).resolve().parents[1]
    bench = app.parents[1]
    python = bench / "env/bin/python"
    if not python.is_file():
        sys.exit("Bench virtual environment not found.")
    sys.path.insert(0, str(app / "qcmc_logic/integrations"))
    from legacy_sql_config import install_config, ready
    if not args.skip_packages:
        run("sudo", "apt-get", "update")
        run("sudo", "apt-get", "install", "-y", "freetds-bin", "tdsodbc", "unixodbc", "ca-certificates")
        uv = shutil.which("uv")
        if uv:
            run(uv, "pip", "install", "--python", python, "--only-binary=:all:", "pyodbc==5.5.0")
        else:
            run(python, "-m", "pip", "install", "--only-binary=:all:", "pyodbc==5.5.0")
    run(python, "-c", "import pyodbc; assert 'FreeTDS' in pyodbc.drivers(), pyodbc.drivers(); print('ODBC: PASS', pyodbc.version)")
    if not install_config(args.config_dir) or not ready():
        sys.exit("Bench configuration incomplete. Obtain the private MIS package and rerun with --config-dir PATH.")
    worker = app / "qcmc_logic/integrations/legacy_sql_provider.py"
    for key, params in (
        ("FG_ACTIVE", ["QC", "%", 0, 1]),
        ("ROLL_ACTIVE", ["QC", "%", 0, 1]),
    ):
        result = subprocess.run([str(python), str(worker)], input=json.dumps({"query": key, "args": params}), text=True, capture_output=True)
        if result.returncode:
            sys.exit("Legacy SQL read failed. Verify network, TLS policy and permissions.")
        print(key, "read: PASS; sample rows:", len(json.loads(result.stdout)))
    print("Bench configuration ready. Enable the intended site and restart Bench if necessary.")

if __name__ == "__main__":
    main()

