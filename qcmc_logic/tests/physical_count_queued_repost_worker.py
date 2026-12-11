"""Run only the designated isolated RQ queue, in a separate process."""
import os,sys,json
from pathlib import Path
import frappe
from rq import Worker
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn

def run(sites,job_id):
    sites=Path(sites).resolve()
    if sites!=Path.cwd() or not sites.parent.name.startswith("pcv2-acceptance-"):raise RuntimeError("Private sites cwd required")
    cfg=json.loads((sites/"erp.qcstyro.local"/"site_config.json").read_text())
    if cfg.get("db_name")!="pcv2_acceptance" or not cfg.get("pcv2_disposable_acceptance") or not cfg["redis_queue"].startswith("redis://127.0.0.1:"):raise RuntimeError("Private queue only")
    with conn(str(sites)):
        from frappe.utils.background_jobs import get_queue
        q=get_queue("pcv2_acceptance")
        if q.job_ids!=[job_id]:raise RuntimeError("Unexpected private queue contents")
        redis=q.connection
    # Native RQ Worker forks a work horse; frappe.execute_job reinitializes
    # the private site from cwd and uses the enqueuing actor.
    if len(sys.argv)>3:
        # Test-only barrier after native repost has committed In Progress,
        # before invoking the unmodified actual stock ledger recalculation.
        from time import monotonic,sleep
        from erpnext.stock.doctype.repost_item_valuation import repost_item_valuation as riv
        marker=sites.parent/"repost-entered";resume=sites.parent/"repost-resume"
        actual=riv.repost_sl_entries
        def paused(doc):
            assert frappe.db.get_value(doc.doctype,doc.name,"status")=="In Progress"
            marker.touch()
            deadline=monotonic()+15
            while not resume.exists():
                if monotonic()>deadline:raise RuntimeError("Private repost barrier timeout")
                sleep(.03)
            return actual(doc)
        riv.repost_sl_entries=paused
    w=Worker([q],connection=redis,name="pcv2-private-worker-"+str(os.getpid()))
    w.work(burst=True,with_scheduler=False)
    from rq.job import Job
    job=Job.fetch(job_id,connection=redis)
    if job.get_status().value!="finished":raise RuntimeError("Native RQ job failed: "+str(job.get_status()))
    print(json.dumps({"job_finished":True,"worker_pid":os.getpid()}))

if __name__=="__main__":run(sys.argv[1],sys.argv[2])
