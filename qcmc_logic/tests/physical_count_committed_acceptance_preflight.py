"""Read-only local isolation preflight. Never expose database credentials."""
import os
import shutil
import subprocess
import inspect
import frappe
from qcmc_logic import physical_count_reservation_v2 as registry

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local disabled feature required")
    rows=frappe.db.sql("select count(*),coalesce(sum(data_length+index_length),0) from information_schema.tables where table_schema=database()")[0]
    grants=frappe.db.sql("show grants")
    # Report only privilege class; grant text can contain credentials.
    global_create=any(" ON *.* " in str(r[0]).upper() and ("ALL PRIVILEGES" in str(r[0]).upper() or "CREATE" in str(r[0]).upper().split(" ON ")[0]) for r in grants)
    root=os.path.realpath(frappe.get_site_path())
    free=shutil.disk_usage(root).free
    return {"local_site":frappe.local.site,"tables":rows[0],"database_bytes":int(rows[1]),"filesystem_free_bytes":free,
            "global_create_privilege":global_create,"local_config_exists":os.path.isfile(os.path.join(root,"site_config.json")),
            "mariadb_dump_available":bool(shutil.which("mariadb-dump") or shutil.which("mysqldump")),
            "feature_enabled":False,
            "private_server_tools":{name:bool(shutil.which(name)) for name in ("mariadbd","mariadb-install-db","mariadb","mariadb-dump","redis-server")},
            "dump_supports_ignore_table_data":"--ignore-table-data" in subprocess.run(["mariadb-dump","--help"],capture_output=True,text=True).stdout,
            "db_connection_config_keys":sorted(k for k in frappe.conf if k.startswith("db_") or k.startswith("redis_")),
            "frappe_init_signature":str(inspect.signature(frappe.init)),
            "frappe_connect_signature":str(inspect.signature(frappe.connect)),
            "largest_tables":[{"table":r[0],"bytes":int(r[1])} for r in frappe.db.sql("select table_name,data_length+index_length from information_schema.tables where table_schema=database() order by data_length+index_length desc limit 12")]}