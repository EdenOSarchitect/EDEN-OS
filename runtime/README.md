# EDEN Unified Runtime v1

This is the first integrated, deployable vertical slice of the EDEN algorithm. It connects a coordinator, bounded remote worker harness, deterministic policy gate, human approval path, independent result verification and a tamper-evident evidence chain.

## Evidence boundary

- IMPLEMENTED: HTTP coordinator, bounded task schema, worker registration, per-worker derived credentials, leases, kill switch, human approval gate, coordinator-side recomputation, SHA-256 evidence chain, worker harness.
- TESTED: see `python -m unittest discover -s runtime -v`.
- NOT IMPLEMENTED in this vertical slice: arbitrary workload plugins, production PKI, multi-tenant isolation, distributed database replication, hardware energy metering, live satellite/edge adapters, and the full learned ChronoNav/Refinery/EBN models.
- NOT MEASURED: physical energy savings. CPU time and task counts are not electrical energy.

## Local run

From repository root:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r runtime/requirements.txt
export EDEN_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export EDEN_WORKER_ENROLLMENT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
docker compose -f runtime/docker-compose.yml up --build
```

Register the worker (admin token required):

```bash
curl -X POST http://localhost:8767/v1/workers \
  -H "Authorization: Bearer $EDEN_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"worker_id":"local-harness-01","capabilities":["sum_squares"]}'
```

Submit a bounded workload:

```bash
curl -X POST http://localhost:8767/v1/jobs \
  -H "Authorization: Bearer $EDEN_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"task_type":"sum_squares","start":0,"end":1000000,"chunk_size":100000}'
```

Check job status at `GET /v1/jobs/{job_id}`. Retrieve its evidence at `GET /v1/evidence/{job_id}`.

## External compute harness

A node joins only after an operator registers its unique ID using `POST /v1/workers`. Run the worker container on a machine whose owner has explicitly authorised participation, with:

- `EDEN_COORDINATOR_URL`: coordinator HTTPS URL;
- `EDEN_WORKER_ID`: registered unique worker ID;
- `EDEN_WORKER_ENROLLMENT_SECRET`: same high-entropy secret configured on coordinator.

The node receives only deterministic integer range tasks. It cannot receive shell commands, arbitrary Python, host files, credentials or unrestricted workload payloads. Per-worker credentials are derived with HMAC; revoke a node with `DELETE /v1/workers/{worker_id}`. Use TLS at the coordinator edge. Keep the enrollment secret private and rotate it if any worker host is compromised.

Workers may be scaled horizontally. SQLite is intentionally a single-coordinator store; do not run multiple coordinator replicas against this file. For a multi-coordinator production fleet, replace the storage adapter with PostgreSQL and transactional row leasing before scaling the control plane.

## Deploy to Render

1. Create a new Render Blueprint from this repository and select `runtime/render.yaml`.
2. Set two dashboard secrets: `EDEN_ADMIN_TOKEN` and `EDEN_WORKER_ENROLLMENT_SECRET` (each at least 32 random characters).
3. Deploy the coordinator and worker services. Confirm `/health` reports healthy.
4. Register `render-worker-01` using the admin API.
5. Scale the worker service only after each additional worker has a unique registered `EDEN_WORKER_ID`. Configure each instance with its own ID.
6. Submit a small test job, verify completion and check the evidence chain.
7. Keep the coordinator single-instance while SQLite is the backing store.

The public website remains a separate Vercel deployment. This runtime does not change DNS or publish the website.
