# EDEN Marble Compute Aggregator (MCA) v0.1

## Purpose
A Marble is a logical compute container backed by explicitly consented, bounded worker contributions. It aggregates resource commitments, partitions work into child tasks, reconciles results and seals parent-level evidence. CPU/GPU/RAM are not physically merged into one machine; this is distributed logical pooling.

## v0.1 contract
- Worker contributions require explicit owner consent and bounded CPU-thread, GPU-device and memory declarations.
- A parent Marble owns the resource commitment, child task identities, result reconciliation and evidence chain.
- Child tasks are deterministic, bounded and assigned to a specific worker.
- Duplicate results and results from unassigned workers are rejected.
- PROVIDENCE uses exact deterministic recomputation for the reference sum_squares workload.
- Sealing requires every child result to verify; the parent records resource totals, output hash and aggregate root.
- Evidence uses a SHA-256 hash chain. It is tamper-evident, not signed or independently anchored.

## Limitations and next gates
This v0.1 is a local reference engine and is not yet wired into the HTTP coordinator or worker wire protocol. It does not prove remote worker connectivity, GPU execution, production security, physical energy use, or Byzantine consensus. Network enrolment and credential rotation, durable persistence, lease recovery, matrix workloads, Freivalds verification, signed evidence, failure injection and scaling benchmarks remain subsequent milestones.
