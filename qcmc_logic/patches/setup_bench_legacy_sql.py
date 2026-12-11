"""Migrate existing private legacy SQL configuration without sudo or network access."""
from qcmc_logic.integrations.legacy_sql_config import install_config

def execute():
    if install_config():
        print("Legacy SQL: Bench configuration ready")
    else:
        print("Legacy SQL: configuration incomplete; run scripts/install_legacy_sql.py")
