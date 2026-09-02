import time

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import load_settings
from brain_research.domain.models import SimulationRequest, SubmissionRequest

settings = load_settings()
adapter = BrainDirectApiAdapter(settings)

exprs = [
    (
        "ts_decay_linear(group_rank(multiply(ts_delta(close, 5), "
        "ts_rank(volume, 10)), subindustry), 10)"
    ),
    (
        "ts_decay_linear(group_neutralize(multiply(close - open, "
        "ts_rank(volume, 20)), subindustry), 10)"
    ),
    (
        "ts_decay_linear(multiply(-group_rank(close - open, subindustry), "
        "ts_rank(volume, 20)), 15)"
    ),
    (
        "ts_decay_linear(-group_rank(divide(close - open, "
        "ts_std_dev(returns, 20)), subindustry), 10)"
    ),
    (
        "ts_decay_linear(group_neutralize(multiply(ts_delta(close, 3), "
        "ts_rank(volume, 10)), subindustry), 8)"
    ),
]

for idx, expr in enumerate(exprs, 1):
    profile = settings.wqb_simulation_matrix[(idx - 1) % len(settings.wqb_simulation_matrix)]
    print("--------------------------------------------------", flush=True)
    print(f"Testing Candidate {idx} ({profile.get('region')}/{profile.get('universe')}): {expr}", flush=True)
    req = SimulationRequest(
        operation_key=f"test-sim-key-{idx}-{int(time.time())}",
        candidate_id=f"test-cand-id-{idx}",
        expression=expr,
        settings=profile,
    )
    res = adapter.simulate(req)
    print(f"  Sim Status: {res.status}", flush=True)
    print(f"  Alpha ID: {res.alpha_id}", flush=True)
    print(f"  Metrics: {res.metrics}", flush=True)
    print(f"  Checks: {res.checks}", flush=True)

    if res.alpha_id:
        sub_req = SubmissionRequest(
            operation_key=f"test-sub-key-{idx}-{int(time.time())}",
            candidate_id=f"test-cand-id-{idx}",
            candidate_fingerprint=f"fp-{idx}",
            alpha_id=res.alpha_id,
            policy_version="v1",
            evidence_refs=[],
        )
        sub_res = adapter.submit(sub_req)
        print(f"  SUBMISSION STATUS: {sub_res.status}", flush=True)
        print(f"  Submission Evidence: {sub_res.evidence_refs}", flush=True)

    time.sleep(2)
