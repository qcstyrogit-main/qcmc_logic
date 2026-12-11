# Bench-wide Legacy SQL setup

Configuration is private to the Bench Linux account, shared by sites on the same Bench:

    sites/legacy-sql/credentials.ini
    sites/legacy-sql/freetds.conf
    sites/legacy-sql/sql2008.conf

Directory mode 0700; file mode 0600. Never store credentials in Git, public assets, or site_config.json. Protect any full Bench backup containing this directory. Use the MIS-approved shared read-only SQL login. Its effective grants must be verified; SQL username alone cannot distinguish individual developers.

## Existing WSL and production

The registered post-model-sync patch setup_bench_legacy_sql copies missing configuration files from the existing home-directory legacy-sql and gnutls profiles, retaining originals for the existing SQL skill. Existing Bench files are not overwritten. Run bench migrate on the intended site and restart the running Bench processes. The provider now requires the Bench-wide path. For already installed prerequisites, the installer can also run with --skip-packages.

## New developers

Obtain the three-file configuration package privately from MIS (not Git). Run as the Bench Linux user:

    cd ~/frappe-bench
    python3 apps/qcmc_logic/scripts/install_legacy_sql.py --config-dir /path/to/private/package

This installs system FreeTDS/unixODBC packages with sudo, installs pyodbc in Bench, imports missing files, and performs read-only smoke tests. A migration patch cannot safely install privileged OS packages or prompt for sudo. It skips missing configuration without blocking unrelated site migrations. Re-run the installer to complete provisioning after a patch has been recorded. Do not use a public directory for the package.

Enable the intended site only after successful setup:

    bench --site YOUR_DEV_SITE set-config legacy_stock_reference '{"enabled": True}' --parse

Restart Bench and test Stock Entry. TLS compatibility remains scoped to the worker process, not global. Runtime does not require ChatGPT Bridge.

Fresh-machine installer, migration and live connection tests remain pending.

