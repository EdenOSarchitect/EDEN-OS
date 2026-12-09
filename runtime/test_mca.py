import unittest
from mca import MarbleComputePool

class MCATests(unittest.TestCase):
    def pool(self):
        p=MarbleComputePool("test-marble", max_workers=4, max_children=100)
        p.contribute("w1", cpu_threads=2, memory_mb=1024, consent=True)
        p.contribute("w2", cpu_threads=4, gpu_devices=1, memory_mb=2048, consent=True)
        return p
    def test_aggregate_seal_and_capacity(self):
        p=self.pool(); tasks=p.partition_sum_squares(0,1000,chunk_size=100)
        for t in tasks: p.submit_result(t["task_id"],t["worker_id"],p.execute(t))
        out=p.verify_and_seal()
        self.assertEqual(out["result"], sum(i*i for i in range(1000)))
        self.assertEqual(out["capacity"]["cpu_threads"],6)
        self.assertTrue(out["evidence_valid"]); self.assertEqual(out["state"],"SEALED")
    def test_requires_consent(self):
        with self.assertRaises(PermissionError): self.pool().contribute("w3", consent=False)
    def test_worker_assignment_and_duplicate(self):
        p=self.pool(); t=p.partition_sum_squares(0,10,chunk_size=10)[0]
        with self.assertRaises(PermissionError): p.submit_result(t["task_id"],"other",285)
        p.submit_result(t["task_id"],t["worker_id"],285)
        with self.assertRaises(ValueError): p.submit_result(t["task_id"],t["worker_id"],285)
    def test_bad_result_rejected(self):
        p=self.pool(); t=p.partition_sum_squares(0,10,chunk_size=10)[0]
        p.submit_result(t["task_id"],t["worker_id"],286)
        with self.assertRaisesRegex(ValueError,"PROVIDENCE rejected"): p.verify_and_seal()
    def test_range_bound(self):
        with self.assertRaises(ValueError): self.pool().partition_sum_squares(0,100_000_001)

if __name__ == "__main__": unittest.main()
