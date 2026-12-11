"""Real Frappe enqueue and independent RQ worker acceptance."""
import json,sys,subprocess,os
from pathlib import Path
import frappe
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn

def enqueue_repost(sites,name,actor,while_running=None,expected_status="Completed"):
    from frappe.utils.background_jobs import get_queue
    with conn(sites):
        assert frappe.conf.get("pcv2_disposable_acceptance")
        assert frappe.db.get_value("Repost Item Valuation",name,"status")=="Queued"
        frappe.set_user(actor)
        q=get_queue("pcv2_acceptance")
        assert q.count==0
        job=frappe.enqueue("erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.execute_reposting_entry",queue="pcv2_acceptance",timeout=40,name=name)
        assert job.kwargs["user"]==actor and job.kwargs["site"]=="erp.qcstyro.local"
        job_id=job.id
        assert q.job_ids==[job_id] and job.get_status().value=="queued"
        assert frappe.db.get_value("Repost Item Valuation",name,"status")=="Queued"
        frappe.db.commit()
    args=[sys.executable,"-m","qcmc_logic.tests.physical_count_queued_repost_worker",str(Path(sites).resolve()),job_id]
    if while_running:
        from time import monotonic,sleep
        marker=Path(sites).parent/"repost-entered";resume=Path(sites).parent/"repost-resume"
        assert not marker.exists() and not resume.exists()
        p=subprocess.Popen(args+["barrier"],cwd=sites,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
        try:
            deadline=monotonic()+12
            while not marker.exists():
                if p.poll() is not None or monotonic()>deadline:raise RuntimeError("Private active repost barrier not reached")
                sleep(.03)
            with conn(sites):
                assert frappe.db.get_value("Repost Item Valuation",name,"status")=="In Progress"
            while_running()
            resume.touch()
            out,err=p.communicate(timeout=40)
        finally:
            resume.touch()
            if p.poll() is None:
                import signal
                os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=10)
            marker.unlink(missing_ok=True);resume.unlink(missing_ok=True)
    else:
        p=subprocess.run(args,cwd=sites,capture_output=True,text=True,timeout=50)
        out,err=p.stdout,p.stderr
    if p.returncode:raise RuntimeError("Private RQ worker failed: "+err[-1500:]+out[-1500:])
    r=json.loads(out.strip().splitlines()[-1])
    assert r["job_finished"] and r["worker_pid"]!=os.getpid()
    with conn(sites):
        status=frappe.db.get_value("Repost Item Valuation",name,"status")
        if status!=expected_status:raise AssertionError("Unexpected native repost document status: "+str(status))
        if expected_status=="Failed":
            from qcmc_logic.physical_count_repost_guard_v2 import BLOCKER
            assert BLOCKER in (frappe.db.get_value("Repost Item Valuation",name,"error_log") or ""),"Expected historical replay blocker missing"
    return r
