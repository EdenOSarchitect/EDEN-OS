import hashlib, os, tempfile, unittest
import eden

class EdenRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        eden.DB_PATH=os.path.join(self.tmp.name,"eden.db")
        eden.ADMIN_TOKEN="a"*48
        eden.ENROLLMENT_SECRET="b"*48
        eden.init_db()
    def tearDown(self): self.tmp.cleanup()
    def test_policy_rejects_unbounded_and_invalid_ranges(self):
        with self.assertRaises(ValueError): eden.policy_check(-1,10,5)
        with self.assertRaises(ValueError): eden.policy_check(0,eden.MAX_RANGE+1,5)
        with self.assertRaises(ValueError): eden.policy_check(0,10,eden.MAX_CHUNK+1)
    def test_worker_registration_claim_and_independent_verification(self):
        jid=eden.create_job({"start":0,"end":1000,"chunk_size":100})
        eden.register_worker("worker-a",["sum_squares"])
        completed=0
        while True:
            task=eden.claim_task("worker-a")
            if not task: break
            value=str(eden.sum_squares(task["start"],task["end"]))
            digest=hashlib.sha256(value.encode()).hexdigest()
            eden.complete_task("worker-a",task["task_id"],value,digest)
            completed+=1
        status=eden.job_status(jid)
        self.assertEqual(status["state"],"completed")
        self.assertEqual(status["result"],str(eden.sum_squares(0,1000)))
        self.assertEqual(completed,10)
        self.assertTrue(eden.evidence_chain_valid(jid))
    def test_bad_worker_result_is_rejected(self):
        jid=eden.create_job({"start":0,"end":10,"chunk_size":10})
        eden.register_worker("worker-b",["sum_squares"])
        task=eden.claim_task("worker-b")
        with self.assertRaises(ValueError): eden.complete_task("worker-b",task["task_id"],"123","bad")
        self.assertEqual(eden.job_status(jid)["state"],"running")
    def test_human_approval_blocks_execution_until_approved(self):
        jid=eden.create_job({"start":0,"end":10,"chunk_size":10,"requires_human_approval":True})
        eden.register_worker("worker-c",["sum_squares"])
        self.assertIsNone(eden.claim_task("worker-c"))
        eden.approve_job(jid,True,"test-operator")
        self.assertIsNotNone(eden.claim_task("worker-c"))
    def test_kill_switch_revokes_active_leases(self):
        jid=eden.create_job({"start":0,"end":10,"chunk_size":10})
        eden.register_worker("worker-d",["sum_squares"])
        task=eden.claim_task("worker-d")
        self.assertIsNotNone(task)
        eden.set_suspended(True,"operator test")
        self.assertIsNone(eden.claim_task("worker-d"))
        value=str(eden.sum_squares(0,10))
        with self.assertRaises(PermissionError):
            eden.complete_task("worker-d",task["task_id"],value,hashlib.sha256(value.encode()).hexdigest())
        eden.set_suspended(False,"")
        self.assertIsNotNone(eden.claim_task("worker-d"))
    def test_worker_credential_is_per_worker(self):
        self.assertNotEqual(eden.worker_token("node-a"),eden.worker_token("node-b"))

if __name__=="__main__": unittest.main()
