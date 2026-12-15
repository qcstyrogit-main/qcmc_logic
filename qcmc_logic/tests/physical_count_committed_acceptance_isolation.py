"""Disposable, socket-only database clone. Source DB is dump/read only.
No root access, source schema changes, source configuration changes, or shared Redis.
Historical Error Log rows omitted; all schema retained. All child processes and data
are confined to a unique 0700 temporary directory and removed on exit.
"""
import os,sys,json,shutil,tempfile,subprocess,socket,secrets,time,signal
from pathlib import Path
import frappe
from qcmc_logic import physical_count_reservation_v2 as registry

def _quote(s):
    b=chr(92)
    return chr(34)+str(s).replace(b,b+b).replace(chr(34),b+chr(34)).replace(chr(10),b+"n").replace(chr(13),b+"r")+chr(34)

def run(mode='committed'):
    if mode not in ('committed','http','migration','fresh_migration'):raise ValueError('Unknown acceptance mode')
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local disabled feature only")
    cfg=frappe.conf
    source=cfg.db_name
    if cfg.db_host not in (None,"","localhost","127.0.0.1","::1"):
        raise RuntimeError("Source database must be local")
    if not source or source=="pcv2_acceptance":raise RuntimeError("Unexpected source database")
    site_path=Path(frappe.get_site_path()).resolve()
    if site_path.name!="erp.qcstyro.local":raise RuntimeError("Unexpected local site path")
    bench=site_path.parent.parent
    python=str(Path(sys.executable).resolve())
    # Resolve executable from bench, not the system Python symlink.
    python=str(bench/"env"/"bin"/"python")
    with tempfile.TemporaryDirectory(prefix="pcv2-acceptance-") as tmp:
        root=Path(tmp);data=root/"data";data.mkdir();sock=str(root/"db.sock")
        procs=[]
        def stop(p):
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill();p.wait()
        def interrupted(signum,frame):raise RuntimeError("Disposable acceptance interrupted")
        old=signal.signal(signal.SIGTERM,interrupted)
        try:
            init=subprocess.run(["mariadb-install-db","--no-defaults","--auth-root-authentication-method=normal","--skip-test-db","--datadir="+str(data)],capture_output=True,timeout=45)
            if init.returncode:raise RuntimeError("Private MariaDB initialization failed: "+init.stderr.decode(errors="replace")[-1000:])
            db=subprocess.Popen(["mariadbd","--no-defaults","--datadir="+str(data),"--socket="+sock,"--skip-networking","--pid-file="+str(root/"db.pid"),"--log-error="+str(root/"db.log"),"--innodb-buffer-pool-size=128M"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            procs.append(db)
            admin=["mariadb","--no-defaults","--protocol=socket","--socket="+sock,"--user=root"]
            for _ in range(80):
                if db.poll() is not None:raise RuntimeError("Private MariaDB exited: "+(root/"db.log").read_text()[-1500:])
                if subprocess.run(admin+["-e","select 1"],capture_output=True).returncode==0:break
                time.sleep(.25)
            else:raise RuntimeError("Private MariaDB unavailable")
            password=secrets.token_hex(24)
            sql="CREATE DATABASE pcv2_acceptance CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER 'pcv2_acceptance'@'localhost' IDENTIFIED BY '"+password+"'; GRANT ALL ON pcv2_acceptance.* TO 'pcv2_acceptance'@'localhost';"
            if subprocess.run(admin,input=sql.encode(),capture_output=True).returncode:raise RuntimeError("Private database setup failed")
            # Keep credentials in an owner-only temporary options file, never in stdout or arguments.
            opts=root/"source.cnf"
            fields={"user":cfg.get("db_user") or source,"password":cfg.db_password}
            if cfg.get("db_socket"):fields["socket"]=cfg.db_socket
            else:
                fields["host"]=cfg.get("db_host") or "localhost"
                if cfg.get("db_port"):fields["port"]=cfg.db_port
            opts.write_text(chr(10).join(["[client]"]+[k+"="+_quote(v) for k,v in fields.items()]+[""]))
            opts.chmod(0o600)
            # Source dump contains no DDL targeting source: no --databases, no writes.
            dump_cmd=["mariadb-dump","--defaults-file="+str(opts),"--single-transaction","--quick","--skip-lock-tables","--no-tablespaces","--ignore-table-data="+source+".tabError Log",source]
            with open(root/"dump.err","wb") as de,open(root/"import.err","wb") as ie:
                dump=subprocess.Popen(dump_cmd,stdout=subprocess.PIPE,stderr=de);procs.append(dump)
                load=subprocess.Popen(admin+["pcv2_acceptance"],stdin=dump.stdout,stdout=subprocess.DEVNULL,stderr=ie);procs.append(load)
                dump.stdout.close()
                lc=load.wait(timeout=150);dc=dump.wait(timeout=30)
            opts.unlink()
            if lc or dc:
                raise RuntimeError("Private clone import failed (dump="+str(dc)+", import="+str(lc)+"); source untouched")
            with socket.socket() as listener:
                listener.bind(("127.0.0.1",0));port=listener.getsockname()[1]
            redis=subprocess.Popen(["redis-server","--bind","127.0.0.1","--port",str(port),"--save","","--appendonly","no","--dir",tmp],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            procs.append(redis)
            for _ in range(40):
                if redis.poll() is not None:raise RuntimeError("Private Redis exited")
                try:
                    with socket.create_connection(("127.0.0.1",port),timeout=.2):break
                except OSError:time.sleep(.1)
            else:raise RuntimeError("Private Redis unavailable")
            (root/"logs").mkdir()
            sites=root/"sites";sites.mkdir();site=sites/"erp.qcstyro.local";site.mkdir()
            (site/"logs").mkdir();(site/"private"/"files").mkdir(parents=True);(site/"public"/"files").mkdir(parents=True)
            shutil.copyfile(site_path.parent/"apps.txt",sites/"apps.txt")
            url="redis://127.0.0.1:"+str(port)
            config={"db_type":"mariadb","db_name":"pcv2_acceptance","db_user":"pcv2_acceptance","db_password":password,
                "db_host":"localhost","db_socket":sock,"redis_cache":url,"redis_queue":url,"redis_socketio":url,
                "pcv2_disposable_acceptance":True,"pause_scheduler":1,"mute_emails":1,"disable_scheduler":1,"server_script_enabled":cfg.get("server_script_enabled",0)}
            (sites/"common_site_config.json").write_text(json.dumps({"server_script_enabled":1,"bench_id":"pcv2-private-"+secrets.token_hex(8),"workers":{"pcv2_acceptance":{"timeout":45}}}))
            (site/"site_config.json").write_text(json.dumps(config));(site/"site_config.json").chmod(0o600)
            module={"http":"qcmc_logic.tests.physical_count_http_acceptance_worker","committed":"qcmc_logic.tests.physical_count_committed_acceptance_worker","migration":"qcmc_logic.tests.physical_count_migration_acceptance_worker","fresh_migration":"qcmc_logic.tests.physical_count_migration_acceptance_worker"}[mode]
            worker=subprocess.Popen([python,"-m",module,str(sites)]+(["fresh"] if mode=="fresh_migration" else []),cwd=str(sites),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            procs.append(worker)
            out,err=worker.communicate(timeout=120)
            if worker.returncode:
                # Only final exception type and message, no config or dump data.
                raise RuntimeError("Disposable worker failed: "+err[-1800:])
            result=json.loads(out.strip().splitlines()[-1])
            result["historical_error_logs_omitted"]=True
            result["isolated_database"]=True
        finally:
            for p in reversed(procs):stop(p)
            signal.signal(signal.SIGTERM,old)
    result["temporary_database_removed"]=not os.path.exists(tmp)
    frappe.db.rollback()
    for fixture in [result["fixture"]]+result.get("extended",{}).get("fixtures",[]):
        if not fixture.startswith("PCV2-COMMIT-") or frappe.db.exists("Item",fixture) or frappe.db.exists("Stock Ledger Entry",{"item_code":fixture}):
            raise RuntimeError("Disposable fixture detected in source database")
    result["source_fixture_absent"]=True
    result["source_feature_enabled"]=registry._enabled()
    return result
def run_http():
    return run("http")
def run_migration():
    return run("migration")
def run_fresh_migration():
    return run("fresh_migration")