#!/usr/bin/env python3
"""EDEN Unified Runtime v1: bounded distributed compute, governance and evidence."""
from __future__ import annotations
import hashlib, hmac, json, os, sqlite3, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

VERSION = "1.0.0"
DB_PATH = os.getenv("EDEN_DB_PATH", "/var/data/eden.db")
ADMIN_TOKEN = os.getenv("EDEN_ADMIN_TOKEN", "")
ENROLLMENT_SECRET = os.getenv("EDEN_WORKER_ENROLLMENT_SECRET", "")
MAX_RANGE = int(os.getenv("EDEN_MAX_RANGE", "100000000"))
LEASE_SECONDS = int(os.getenv("EDEN_LEASE_SECONDS", "30"))
MAX_CHUNK = int(os.getenv("EDEN_MAX_CHUNK", "1000000"))
_lock = threading.RLock()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def worker_token(worker_id):
    return hmac.new(ENROLLMENT_SECRET.encode(), ("eden-worker:"+worker_id).encode(), hashlib.sha256).hexdigest()

def connect():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=20, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=20000")
    return c

def init_db():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, state TEXT NOT NULL, task_type TEXT NOT NULL,
          start INTEGER NOT NULL, end INTEGER NOT NULL, chunk_size INTEGER NOT NULL,
          total_tasks INTEGER NOT NULL, created_at INTEGER NOT NULL,
          approved_at INTEGER, risk TEXT NOT NULL, plan_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks(
          id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
          start INTEGER NOT NULL, end INTEGER NOT NULL, state TEXT NOT NULL,
          worker_id TEXT, lease_until INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
          result TEXT, digest TEXT, completed_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS tasks_claim_idx ON tasks(state, lease_until);
        CREATE TABLE IF NOT EXISTS workers(
          id TEXT PRIMARY KEY, capabilities TEXT NOT NULL, status TEXT NOT NULL,
          registered_at INTEGER NOT NULL, last_seen INTEGER
        );
        CREATE TABLE IF NOT EXISTS evidence(
          seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
          event TEXT NOT NULL, payload TEXT NOT NULL, previous_hash TEXT NOT NULL,
          event_hash TEXT NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS system_state(
          id INTEGER PRIMARY KEY CHECK(id=1), suspended INTEGER NOT NULL,
          reason TEXT NOT NULL, changed_at INTEGER NOT NULL
        );
        INSERT OR IGNORE INTO system_state(id,suspended,reason,changed_at)
          VALUES(1,0,'',unixepoch());
        """)

def record(c, job_id, event, payload):
    prev = c.execute("SELECT event_hash FROM evidence ORDER BY seq DESC LIMIT 1").fetchone()
    previous = prev["event_hash"] if prev else "0"*64
    body = {"job_id":job_id,"event":event,"payload":payload,"previous_hash":previous}
    digest = sha(canonical(body))
    c.execute("INSERT INTO evidence(job_id,event,payload,previous_hash,event_hash,created_at) VALUES(?,?,?,?,?,?)",
              (job_id,event,canonical(payload),previous,digest,int(time.time())))
    return digest

def sum_squares(start, end):
    n = end-start
    return (end-1)*end*(2*end-1)//6 - (start-1)*start*(2*start-1)//6 if n else 0

def policy_check(start, end, chunk_size):
    if not isinstance(start,int) or not isinstance(end,int) or not isinstance(chunk_size,int):
        raise ValueError("start, end and chunk_size must be integers")
    if start < 0 or end <= start or end-start > MAX_RANGE:
        raise ValueError("range must be positive and within EDEN_MAX_RANGE")
    if chunk_size < 1 or chunk_size > MAX_CHUNK:
        raise ValueError("chunk_size outside configured limits")
    return True

def create_job(body):
    task_type = body.get("task_type", "sum_squares")
    if task_type != "sum_squares":
        raise ValueError("Only the bounded sum_squares task is enabled in v1")
    start, end = body.get("start"), body.get("end")
    chunk_size = body.get("chunk_size", 100000)
    policy_check(start,end,chunk_size)
    needs_approval = bool(body.get("requires_human_approval", False))
    job_id = "job_"+uuid.uuid4().hex
    now = int(time.time())
    chunks = [(a,min(a+chunk_size,end)) for a in range(start,end,chunk_size)]
    plan = {
      "pipeline":["SENSE","INGEST","DECOMPOSE","MEASURE","EVALUATE","OPTIMISE","AUTHORISE","EXECUTE","RECOVER","VERIFY","RECORD","LEARN"],
      "modules":{"AURA":"OBSERVATION","MANIFOLD":"VALIDATED","CHRYSALIS":"DECOMPOSED",
        "REFINERY":"BASELINE_ESTIMATED","EBN":"CONFIDENCE_ESTIMATED","SHADOW":"COUNTERFACTUAL_ESTIMATED",
        "VSURF":"FULL_FIDELITY_INTEGER_TASK","CHRONONAV":"CHUNKED_FIFO_V1","GUARDIAN":"POLICY_CHECKED",
        "ECARE":"DISTRIBUTED_WORKER_QUEUE","PROVIDENCE":"COORDINATOR_RECOMPUTATION","MARBLES":"HASH_CHAIN"},
      "baseline":{"operations":end-start,"method":"integer sum-of-squares range"},
      "optimisation":{"strategy":"bounded chunk parallelism","chunk_count":len(chunks),"chunk_size":chunk_size},
      "confidence":{"level":"NOT_CALIBRATED","basis":"learned EBN calibration is not connected in v1"},
      "risk":"REQUIRES_APPROVAL" if needs_approval else "LOW"
    }
    with _lock, connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
          (job_id,"awaiting_approval" if needs_approval else "queued",task_type,start,end,chunk_size,len(chunks),now,None,
           "REQUIRES_APPROVAL" if needs_approval else "LOW",canonical(plan)))
        for a,b in chunks:
            c.execute("INSERT INTO tasks(id,job_id,start,end,state) VALUES(?,?,?,?,?)",
                      ("task_"+uuid.uuid4().hex,job_id,a,b,"queued" if not needs_approval else "blocked"))
        record(c,job_id,"REQUEST_ACCEPTED",{"request":body,"plan":plan})
        record(c,job_id,"GUARDIAN_DECISION",{"decision":"REQUIRE_HUMAN_APPROVAL" if needs_approval else "ALLOW","policy":"eden-guardian-v1"})
        c.commit()
    return job_id

def register_worker(worker_id, capabilities):
    if not worker_id or len(worker_id)>100 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in worker_id):
        raise ValueError("worker_id must be 1-100 URL-safe characters")
    caps = capabilities if isinstance(capabilities,list) else ["sum_squares"]
    if "sum_squares" not in caps:
        raise ValueError("worker must declare sum_squares capability")
    with connect() as c:
        c.execute("INSERT INTO workers(id,capabilities,status,registered_at,last_seen) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(id) DO UPDATE SET capabilities=excluded.capabilities,status='active'",
                  (worker_id,canonical(caps),"active",int(time.time()),int(time.time())))
    return {"worker_id":worker_id,"status":"active","token_scheme":"HMAC-derived per-worker credential"}

def claim_task(worker_id):
    now=int(time.time())
    with _lock, connect() as c:
        c.execute("BEGIN IMMEDIATE")
        state=c.execute("SELECT suspended,reason FROM system_state WHERE id=1").fetchone()
        if state["suspended"]:
            c.rollback(); return None
        worker=c.execute("SELECT * FROM workers WHERE id=? AND status='active'",(worker_id,)).fetchone()
        if not worker:
            c.rollback(); raise PermissionError("worker is not registered")
        task=c.execute("""SELECT t.* FROM tasks t JOIN jobs j ON j.id=t.job_id
          WHERE j.state IN ('queued','running') AND
          ((t.state='queued') OR (t.state='leased' AND t.lease_until < ?))
          ORDER BY j.created_at,t.start LIMIT 1""",(now,)).fetchone()
        if not task:
            c.commit(); return None
        until=now+LEASE_SECONDS
        c.execute("UPDATE tasks SET state='leased',worker_id=?,lease_until=?,attempts=attempts+1 WHERE id=?",
                  (worker_id,until,task["id"]))
        c.execute("UPDATE jobs SET state='running' WHERE id=? AND state='queued'",(task["job_id"],))
        record(c,task["job_id"],"TASK_LEASED",{"task_id":task["id"],"worker_id":worker_id,"lease_until":until})
        c.commit()
        return {"task_id":task["id"],"job_id":task["job_id"],"task_type":"sum_squares",
                "start":task["start"],"end":task["end"],"lease_until":until}

def complete_task(worker_id, task_id, result, digest):
    now=int(time.time())
    with _lock, connect() as c:
        c.execute("BEGIN IMMEDIATE")
        task=c.execute("SELECT * FROM tasks WHERE id=?",(task_id,)).fetchone()
        if not task or task["state"]!="leased" or task["worker_id"]!=worker_id or (task["lease_until"] or 0)<now:
            c.rollback(); raise PermissionError("task lease missing, expired or owned by another worker")
        expected=str(sum_squares(task["start"],task["end"]))
        expected_digest=sha(expected)
        if str(result)!=expected or not hmac.compare_digest(str(digest),expected_digest):
            c.execute("UPDATE tasks SET state='queued',worker_id=NULL,lease_until=NULL WHERE id=?",(task_id,))
            record(c,task["job_id"],"TASK_REJECTED",{"task_id":task_id,"worker_id":worker_id,"reason":"independent verification mismatch"})
            c.commit()
            raise ValueError("worker result failed independent verification")
        c.execute("UPDATE tasks SET state='completed',result=?,digest=?,completed_at=?,lease_until=NULL WHERE id=?",
                  (expected,expected_digest,now,task_id))
        record(c,task["job_id"],"TASK_VERIFIED",{"task_id":task_id,"worker_id":worker_id,"result_digest":expected_digest,
                                                 "range":[task["start"],task["end"]]})
        remaining=c.execute("SELECT COUNT(*) n FROM tasks WHERE job_id=? AND state!='completed'",(task["job_id"],)).fetchone()["n"]
        if remaining==0:
            job=c.execute("SELECT * FROM jobs WHERE id=?",(task["job_id"],)).fetchone()
            rows=c.execute("SELECT result FROM tasks WHERE job_id=? ORDER BY start",(task["job_id"],)).fetchall()
            total=sum(int(r["result"]) for r in rows)
            final_expected=sum_squares(job["start"],job["end"])
            if total!=final_expected:
                c.execute("UPDATE jobs SET state='failed' WHERE id=?",(job["id"],))
                record(c,job["id"],"JOB_FAILED",{"reason":"aggregate recomputation mismatch"})
            else:
                final_digest=sha(str(total))
                record(c,job["id"],"PROVIDENCE_VERIFIED",{"result":str(total),"digest":final_digest,"verification":"INDEPENDENT_RECOMPUTATION"})
                record(c,job["id"],"MARBLE_COMMITTED",{"result_digest":final_digest,"evidence":"HASH_CHAIN","status":"VERIFIED"})
                record(c,job["id"],"VALUE_LEDGER_RECONCILED",{"operations":job["end"]-job["start"],"tasks":job["total_tasks"],"energy":"NOT_MEASURED"})
                c.execute("UPDATE jobs SET state='completed' WHERE id=?",(job["id"],))
        c.commit()
    return {"accepted":True,"verified":True}

def approve_job(job_id, approved, actor):
    with _lock, connect() as c:
        c.execute("BEGIN IMMEDIATE")
        job=c.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not job or job["state"]!="awaiting_approval":
            c.rollback(); raise ValueError("job is not awaiting approval")
        if approved:
            c.execute("UPDATE jobs SET state='queued',approved_at=? WHERE id=?",(int(time.time()),job_id))
            c.execute("UPDATE tasks SET state='queued' WHERE job_id=?",(job_id,))
            decision="HUMAN_APPROVED"
        else:
            c.execute("UPDATE jobs SET state='denied',approved_at=? WHERE id=?",(int(time.time()),job_id))
            c.execute("UPDATE tasks SET state='blocked' WHERE job_id=?",(job_id,))
            decision="HUMAN_DENIED"
        record(c,job_id,decision,{"actor":actor,"approval":bool(approved)})
        c.commit()
    return {"job_id":job_id,"decision":decision}

def set_suspended(suspended, reason):
    with _lock, connect() as c:
        c.execute("BEGIN IMMEDIATE")
        now=int(time.time())
        c.execute("UPDATE system_state SET suspended=?,reason=?,changed_at=? WHERE id=1",
                  (1 if suspended else 0,reason,now))
        if suspended:
            c.execute("UPDATE tasks SET state='queued',worker_id=NULL,lease_until=NULL WHERE state='leased'")
        record(c,"SYSTEM","SYSTEM_SUSPENDED" if suspended else "SYSTEM_RESUMED",
               {"reason":reason,"outstanding_leases_revoked":bool(suspended)})
        c.commit()
    return {"suspended":bool(suspended),"reason":reason}

def job_status(job_id):
    with connect() as c:
        job=c.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not job: return None
        tasks=c.execute("SELECT state,COUNT(*) n FROM tasks WHERE job_id=? GROUP BY state",(job_id,)).fetchall()
        events=c.execute("SELECT seq,event,event_hash,created_at FROM evidence WHERE job_id=? ORDER BY seq",(job_id,)).fetchall()
        completed=c.execute("SELECT result FROM tasks WHERE job_id=? AND state='completed' ORDER BY start",(job_id,)).fetchall()
        done=sum(int(x["result"]) for x in completed)
        plan=json.loads(job["plan_json"])
        return {"job_id":job_id,"state":job["state"],"task_type":job["task_type"],
          "range":[job["start"],job["end"]],"progress":{"completed":sum(x["n"] for x in tasks if x["state"]=="completed"),
          "total":job["total_tasks"],"states":{x["state"]:x["n"] for x in tasks}},
          "partial_result":str(done) if completed else None,
          "result":str(done) if job["state"]=="completed" else None,
          "plan":plan,"evidence":[dict(x) for x in events]}

def evidence_chain_valid(job_id):
    # Evidence is one global append-only chain; validate every link, not a per-job fragment.
    with connect() as c:
        rows=c.execute("SELECT * FROM evidence ORDER BY seq").fetchall()
    previous="0"*64
    found=False
    for row in rows:
        if row["previous_hash"]!=previous: return False
        body={"job_id":row["job_id"],"event":row["event"],"payload":json.loads(row["payload"]),"previous_hash":row["previous_hash"]}
        if sha(canonical(body))!=row["event_hash"]: return False
        previous=row["event_hash"]
        found = found or row["job_id"]==job_id
    return found

def send_json(h, status, data):
    raw=canonical(data).encode()
    h.send_response(status); h.send_header("Content-Type","application/json"); h.send_header("Content-Length",str(len(raw))); h.send_header("Cache-Control","no-store"); h.end_headers(); h.wfile.write(raw)

class Handler(BaseHTTPRequestHandler):
    server_version="EDENRuntime/1.0"
    def log_message(self, fmt, *args): print("%s - %s"%(self.client_address[0],fmt%args),flush=True)
    def body(self):
        n=int(self.headers.get("Content-Length","0"))
        if n>1_000_000: raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")
    def admin(self):
        token=self.headers.get("Authorization","").removeprefix("Bearer ")
        if not ADMIN_TOKEN or not hmac.compare_digest(token,ADMIN_TOKEN): raise PermissionError("admin authentication required")
    def worker(self):
        wid=self.headers.get("X-Worker-ID","")
        token=self.headers.get("Authorization","").removeprefix("Bearer ")
        if not ENROLLMENT_SECRET or not hmac.compare_digest(token,worker_token(wid)): raise PermissionError("worker authentication failed")
        return wid
    def do_GET(self):
        path=urlparse(self.path).path
        try:
            if path=="/health":
                with connect() as c:
                    workers=c.execute("SELECT COUNT(*) n FROM workers WHERE status='active'").fetchone()["n"]
                    state=c.execute("SELECT suspended,reason FROM system_state WHERE id=1").fetchone()
                return send_json(self,200,{"status":"ok","version":VERSION,"suspended":bool(state["suspended"]),
                  "suspend_reason":state["reason"],"registered_workers":workers,
                  "modules":{"AURA":"implemented: host snapshot","MANIFOLD":"implemented: request validation",
                    "CHRYSALIS":"implemented: range decomposition","REFINERY":"baseline accounting v1",
                    "EBN":"NOT_INTEGRATED: learned calibration adapter pending","SHADOW":"NOT_INTEGRATED: counterfactual evaluator pending",
                    "VSURF":"exact integer representation","CHRONONAV":"FIFO chunk scheduler v1; optimiser adapter pending","GUARDIAN":"policy + approval gate",
                    "ECARE":"distributed worker queue","PROVIDENCE":"independent recomputation","MARBLES":"unsigned SHA-256 hash chain",
                    "VALUE_LEDGER":"resource and operation reconciliation; physical energy not measured"}})
            if path.startswith("/v1/jobs/"):
                self.admin(); jid=path.rsplit("/",1)[-1]; result=job_status(jid)
                return send_json(self,200 if result else 404,result or {"error":"not found"})
            if path.startswith("/v1/evidence/"):
                self.admin(); jid=path.rsplit("/",1)[-1]; result=job_status(jid)
                if not result: return send_json(self,404,{"error":"not found"})
                return send_json(self,200,{"job_id":jid,"chain_valid":evidence_chain_valid(jid),"events":result["evidence"]})
            return send_json(self,404,{"error":"not found"})
        except PermissionError as e: return send_json(self,401,{"error":str(e)})
        except Exception as e: return send_json(self,400,{"error":str(e)})
    def do_POST(self):
        path=urlparse(self.path).path
        try:
            data=self.body()
            if path=="/v1/jobs":
                self.admin()
                # AURA: capture bounded host facts; no sensitive environment values.
                data["observation"]={"timestamp":int(time.time()),"platform":os.name,"cpu_count":os.cpu_count()}
                jid=create_job(data)
                return send_json(self,202,{"job_id":jid,"state":"awaiting_approval" if data.get("requires_human_approval") else "queued"})
            if path=="/v1/workers":
                self.admin(); result=register_worker(data.get("worker_id"),data.get("capabilities"))
                return send_json(self,201,result)
            if path=="/v1/approve":
                self.admin(); return send_json(self,200,approve_job(data.get("job_id"),bool(data.get("approved")),data.get("actor","admin")))
            if path=="/v1/system/suspend":
                self.admin(); return send_json(self,200,set_suspended(True,str(data.get("reason","operator suspension"))))
            if path=="/v1/system/resume":
                self.admin(); return send_json(self,200,set_suspended(False,""))
            if path=="/v1/claim":
                wid=self.worker(); task=claim_task(wid)
                return send_json(self,200,{"task":task})
            if path=="/v1/complete":
                wid=self.worker(); return send_json(self,200,complete_task(wid,data.get("task_id"),data.get("result"),data.get("digest")))
            if path=="/v1/heartbeat":
                wid=self.worker()
                with connect() as c: c.execute("UPDATE workers SET last_seen=? WHERE id=? AND status='active'",(int(time.time()),wid))
                return send_json(self,200,{"worker_id":wid,"alive":True})
            return send_json(self,404,{"error":"not found"})
        except PermissionError as e: return send_json(self,401,{"error":str(e)})
        except ValueError as e: return send_json(self,400,{"error":str(e)})
        except Exception as e: return send_json(self,500,{"error":str(e)})
    def do_DELETE(self):
        try:
            self.admin()
            path=urlparse(self.path).path
            if path.startswith("/v1/workers/"):
                wid=path.rsplit("/",1)[-1]
                with _lock, connect() as c:
                    c.execute("BEGIN IMMEDIATE")
                    c.execute("UPDATE workers SET status='revoked' WHERE id=?",(wid,))
                    c.execute("UPDATE tasks SET state='queued',worker_id=NULL,lease_until=NULL WHERE worker_id=? AND state='leased'",(wid,))
                    record(c,"SYSTEM","WORKER_REVOKED",{"worker_id":wid})
                    c.commit()
                return send_json(self,200,{"worker_id":wid,"status":"revoked"})
            return send_json(self,404,{"error":"not found"})
        except PermissionError as e: return send_json(self,401,{"error":str(e)})

def main():
    if not ADMIN_TOKEN or len(ADMIN_TOKEN)<32: raise SystemExit("EDEN_ADMIN_TOKEN must be set to a random value of at least 32 characters")
    if not ENROLLMENT_SECRET or len(ENROLLMENT_SECRET)<32: raise SystemExit("EDEN_WORKER_ENROLLMENT_SECRET must be set to a random value of at least 32 characters")
    init_db()
    host=os.getenv("HOST","0.0.0.0"); port=int(os.getenv("PORT","8767"))
    print(f"EDEN Runtime {VERSION} listening on {host}:{port}",flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=="__main__": main()
