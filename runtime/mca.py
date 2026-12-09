"""EDEN Marble Compute Aggregator v0.1: bounded logical compute pooling."""
from __future__ import annotations
import hashlib, json, time, uuid
from dataclasses import asdict, dataclass

VERSION = "0.1.0"
MAX_WORKERS, MAX_CHILDREN, MAX_RANGE = 256, 4096, 100_000_000

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()

@dataclass(frozen=True)
class Contribution:
    worker_id: str
    cpu_threads: int = 1
    gpu_devices: int = 0
    memory_mb: int = 512
    consent: bool = False

class MarbleComputePool:
    """A parent Marble aggregating consented worker capacity and child results."""
    def __init__(self, marble_id=None, *, max_workers=MAX_WORKERS, max_children=MAX_CHILDREN):
        if not 1 <= max_workers <= MAX_WORKERS or not 1 <= max_children <= MAX_CHILDREN:
            raise ValueError("pool limits outside safe bounds")
        self.marble_id = marble_id or "mca-" + uuid.uuid4().hex
        self.max_workers, self.max_children = max_workers, max_children
        self.contributions, self.children, self.results, self.events = {}, {}, {}, []
        self.state = "OPEN"
        self._record("MARBLE_CREATED", {"version": VERSION, "max_workers": max_workers,
                                        "max_children": max_children})

    def _record(self, event, payload):
        prev = self.events[-1]["hash"] if self.events else "0" * 64
        body = {"seq": len(self.events)+1, "marble_id": self.marble_id,
                "event": event, "payload": payload, "previous_hash": prev}
        self.events.append({**body, "hash": digest(body), "created_at": int(time.time())})

    def contribute(self, worker_id, *, cpu_threads=1, gpu_devices=0, memory_mb=512, consent=False):
        if self.state != "OPEN": raise ValueError("Marble is not open")
        if not consent: raise PermissionError("explicit worker-owner consent required")
        if not worker_id or len(worker_id) > 128 or worker_id in self.contributions:
            raise ValueError("invalid or duplicate worker")
        if len(self.contributions) >= self.max_workers: raise ValueError("worker ceiling reached")
        if not 1 <= cpu_threads <= 256 or not 0 <= gpu_devices <= 64 or not 128 <= memory_mb <= 1_048_576:
            raise ValueError("resource contribution outside limits")
        c = Contribution(worker_id, cpu_threads, gpu_devices, memory_mb, consent)
        self.contributions[worker_id] = c
        self._record("WORKER_CONTRIBUTED", asdict(c))

    @property
    def capacity(self):
        return {"workers": len(self.contributions),
                "cpu_threads": sum(x.cpu_threads for x in self.contributions.values()),
                "gpu_devices": sum(x.gpu_devices for x in self.contributions.values()),
                "memory_mb": sum(x.memory_mb for x in self.contributions.values())}

    def partition_sum_squares(self, start, end, *, chunk_size=100_000):
        if self.state != "OPEN" or not self.contributions: raise ValueError("open Marble and contributors required")
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end-start > MAX_RANGE:
            raise ValueError("range outside configured bounds")
        if not 1 <= chunk_size <= 1_000_000: raise ValueError("chunk size outside bounds")
        chunks = [(a, min(a+chunk_size, end)) for a in range(start, end, chunk_size)]
        if len(chunks) > self.max_children: raise ValueError("child task ceiling exceeded")
        workers = sorted(self.contributions)
        for i, (a, b) in enumerate(chunks):
            task = {"task_id": f"{self.marble_id}-c{i:05d}", "worker_id": workers[i % len(workers)],
                    "task_type": "sum_squares", "start": a, "end": b}
            task["input_hash"] = digest(task)
            self.children[task["task_id"]] = task
            self._record("CHILD_TASK_CREATED", task)
        return list(self.children.values())

    @staticmethod
    def execute(task):
        a, b = task["start"], task["end"]
        if task.get("task_type") != "sum_squares" or not isinstance(a, int) or not isinstance(b, int) or a < 0 or b <= a or b-a > 1_000_000:
            raise ValueError("unsupported or unbounded task")
        return sum(i*i for i in range(a, b))

    def submit_result(self, task_id, worker_id, result):
        task = self.children.get(task_id)
        if not task: raise KeyError("unknown child task")
        if task["worker_id"] != worker_id: raise PermissionError("worker not assigned to task")
        if task_id in self.results: raise ValueError("duplicate child result")
        if not isinstance(result, int) or result < 0: raise ValueError("invalid result")
        self.results[task_id] = {"worker_id": worker_id, "result": result, "result_hash": digest(result)}
        self._record("CHILD_RESULT_RECEIVED", {"task_id": task_id, **self.results[task_id]})

    def verify_and_seal(self):
        if self.state != "OPEN" or not self.children or len(self.results) != len(self.children):
            raise ValueError("cannot seal: child results incomplete or Marble not open")
        total = 0
        for tid, task in self.children.items():
            got = self.results[tid]["result"]
            if got != self.execute(task):
                self._record("CHILD_RESULT_REJECTED", {"task_id": tid, "reason": "PROVIDENCE_MISMATCH"})
                raise ValueError("PROVIDENCE rejected child result")
            total += got
            self._record("CHILD_RESULT_VERIFIED", {"task_id": tid, "result_hash": self.results[tid]["result_hash"]})
        root = digest({"marble_id": self.marble_id, "capacity": self.capacity,
                       "children": self.children, "results": self.results, "result": total})
        self._record("PARENT_MARBLE_SEALED", {"result": total, "result_hash": digest(total),
                    "children": len(self.children), "capacity": self.capacity, "aggregate_root": root})
        self.state = "SEALED"
        return {"marble_id": self.marble_id, "state": self.state, "result": total,
                "children": len(self.children), "capacity": self.capacity,
                "aggregate_root": root, "evidence_valid": self.verify_evidence()}

    def verify_evidence(self):
        prev = "0" * 64
        for seq, event in enumerate(self.events, 1):
            body = {k: event[k] for k in ("seq", "marble_id", "event", "payload", "previous_hash")}
            if event["seq"] != seq or event["previous_hash"] != prev or event["hash"] != digest(body):
                return False
            prev = event["hash"]
        return True

    def export(self):
        return {"marble_id": self.marble_id, "version": VERSION, "state": self.state,
                "capacity": self.capacity, "children": list(self.children.values()),
                "results": self.results, "evidence": self.events, "evidence_valid": self.verify_evidence()}
