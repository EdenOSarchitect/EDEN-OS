#!/usr/bin/env python3
"""Opt-in EDEN worker harness. Executes only the bounded sum_squares operation."""
import hashlib, hmac, json, os, time, urllib.error, urllib.request

_COORD=os.environ["EDEN_COORDINATOR_URL"].rstrip("/")
COORD=_COORD if _COORD.startswith(("http://","https://")) else "https://"+_COORD
WORKER_ID=os.environ["EDEN_WORKER_ID"]
ENROLL=os.environ["EDEN_WORKER_ENROLLMENT_SECRET"]
POLL=float(os.getenv("EDEN_POLL_SECONDS","1.0"))
def token():
    return hmac.new(ENROLL.encode(),("eden-worker:"+WORKER_ID).encode(),hashlib.sha256).hexdigest()
def request(path,payload=None):
    body=json.dumps(payload or {},separators=(",",":" )).encode()
    req=urllib.request.Request(COORD+path,data=body if payload is not None else None,
      headers={"Authorization":"Bearer "+token(),"X-Worker-ID":WORKER_ID,"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=20) as r: return json.loads(r.read())
def run(task):
    if task["task_type"]!="sum_squares": raise ValueError("unsupported task type")
    a,b=task["start"],task["end"]
    value=(b-1)*b*(2*b-1)//6-(a-1)*a*(2*a-1)//6 if b>a else 0
    result=str(value)
    return result,hashlib.sha256(result.encode()).hexdigest()
def main():
    print("EDEN worker harness starting: "+WORKER_ID,flush=True)
    while True:
        try:
            request("/v1/heartbeat",{})
            task=request("/v1/claim",{}).get("task")
            if not task:
                time.sleep(POLL); continue
            result,digest=run(task)
            request("/v1/complete",{"task_id":task["task_id"],"result":result,"digest":digest})
            print("verified task "+task["task_id"],flush=True)
        except urllib.error.HTTPError as e:
            if e.code in (401,403): raise SystemExit("worker rejected by coordinator; check registration and secret")
            print("coordinator HTTP error: "+str(e),flush=True); time.sleep(2)
        except Exception as e:
            print("worker transient error: "+str(e),flush=True); time.sleep(2)
if __name__=="__main__": main()
