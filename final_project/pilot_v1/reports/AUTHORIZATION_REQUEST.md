# What Kiko has to approve before a hosted SWE-bench-Live run

Nothing in this package can spend money or download a benchmark image. The shipped provider configuration is disabled, the spending ledger refuses every request without a complete written authorization, and no live transport exists in the code. This note lists the decisions that only Kiko can make. It asks for no approval by itself.

## Blockers found on 10 December 2026

| Blocker | Observed | What unblocks it |
|---|---|---|
| Dataset shard | `huggingface.co` is not reachable from the Claude session. The shard is one file of 14,414,296 bytes with SHA-256 a6375fbe7a55cb96... in the source lock. | Allow that host for the session, or run `experiments/benchmark/fetch_lite.py --fetch-to` yourself into a directory outside every worker mount. |
| Task images | No Docker daemon on either inspected host. The pinned evaluation guide estimates 4 CPUs and 16 GB RAM for one instance. Kiko's Mac is Apple Silicon and the images are built for x86-64 Linux. | A native x86-64 Linux host with Docker, or a decision to accept emulation and label its timings. Image sizes are unmeasured. Sum the unique compressed layer sizes from the registry manifests before pulling anything. |
| Model spending | Authorized amount is 0. | A written authorization with every field of `configs/provider.disabled.json` filled in. |
| Hosted worker | Not built. The backend has the sandbox, the request and reply format and the broker's admission logic. It has no agent loop and no inference socket into the sandbox. | Engineering work after the first image is measured. |

## Fields of a written authorization

`authorization_id`, `backend`, `model_id`, `max_total_requests`, `max_total_usd`, `max_input_tokens_per_request`, `max_output_tokens_per_request`, `usd_per_million_input_tokens`, `usd_per_million_output_tokens`, `inflight_margin_usd`, `rate_source` and `rate_checked_on`. Take both rates from the provider's rate sheet on the day of the run and record where they came from. The ledger admits a request only when completed charges plus outstanding reservations plus the new upper charge fit under the dollar cap minus the margin. A timeout keeps its reservation outstanding until Kiko reconciles it.

## Cost envelope

One trial collects seven model workflows. They are the initial workflow, the diagnostic, blind repair, guided repair, restart, the larger initial solve and, if adopted, the front-loaded control. Delivery and abstention need no generation. With `c` calls per workflow at most, the upper bound for `n` trials is

`n x 7 x c x (max_input_tokens x input_rate + max_output_tokens x output_rate) / 1,000,000` dollars.

`ledger.cost_envelope` computes this and refuses to run with a missing rate. No dollar figure is given here, because the request shapes and call counts of a real agent on these tasks have not been measured. Measure one task first with a small cap, then fill in the envelope for five.

## Order of work once approved

1. Fetch the shard into evaluator custody and build the public projection with `realpilot.swebench_live.project`. Resolve each image digest before projecting.
2. Freeze five tasks across at least two repositories with `scripts/freeze_pilot.py`.
3. Measure one image on the chosen host. Record disk before and after, peak memory, CPU and wall time.
4. Port the sandbox launcher to the task container and rerun `scripts/custody_checks.py` there.
5. Only then enable the broker with the written authorization.
