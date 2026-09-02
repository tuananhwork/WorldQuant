import time, json, logging, sys
from brain_research.config import load_settings
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.persistence.runtime import QuotaGuard, DomainStateRepository, create_runtime_engine
from brain_research.domain.models import SimulationRequest, SubmissionRequest
from brain_research.persistence.submissions import SqlAlchemySubmissionStore

settings = load_settings()
engine = create_runtime_engine(settings)
quota = QuotaGuard(engine)
repo = DomainStateRepository(engine)
sub_store = SqlAlchemySubmissionStore(engine)
adapter = BrainDirectApiAdapter(settings, quota_guard=quota, simulation_store=repo, submission_store=sub_store)

client = adapter._client()
headers = adapter._headers(client)

# Candidate expressions with unique decay / volatility window parameters
candidates = [
    # Candidate 1 (Window 25 / 8 / 12)
    ("alpha_opt_1", "ts_decay_linear(group_neutralize(multiply(divide(subtract(open, close), multiply(vwap, ts_std_dev(returns, 25))), ts_rank(volume, 8)), subindustry), 12)"),
    
    # Candidate 2 (Window 35 / 12 / 8)
    ("alpha_opt_2", "ts_decay_linear(group_neutralize(multiply(divide(subtract(open, close), multiply(vwap, ts_std_dev(returns, 35))), ts_rank(volume, 12)), subindustry), 8)"),
    
    # Candidate 3 (Window 18 / 6 / 10)
    ("alpha_opt_3", "ts_decay_linear(group_neutralize(multiply(divide(subtract(open, close), multiply(vwap, ts_std_dev(returns, 18))), ts_rank(volume, 6)), subindustry), 10)"),
]

submitted = []

for idx, (cid, expr) in enumerate(candidates):
    matrix_profile = settings.wqb_simulation_matrix[idx % len(settings.wqb_simulation_matrix)]
    region = matrix_profile.get("region", "USA")
    universe = matrix_profile.get("universe", "TOP3000")
    delay = int(matrix_profile.get("delay", 1))
    decay = int(matrix_profile.get("decay", 6))
    
    print(f"\n==========================================", flush=True)
    print(f"Processing candidate [{cid}] (Matrix: region={region}, universe={universe}): {expr}", flush=True)
    
    # Post simulation
    payload = {
        "type": "REGULAR",
        "settings": {
            "instrumentType": matrix_profile.get("instrumentType", "EQUITY"),
            "region": region,
            "universe": universe,
            "delay": delay,
            "decay": decay,
            "neutralization": "SUBINDUSTRY",
            "truncation": 0.08,
            "pasteurization": "ON",
            "unitHandling": "VERIFY",
            "nanHandling": "OFF",
            "maxTrade": "OFF",
            "maxPosition": "OFF",
            "language": "FASTEXPR",
            "visualization": False
        },
        "regular": expr
    }
    resp = client.post("https://api.worldquantbrain.com/simulations", headers=headers, json=payload)
    if resp.status_code not in (200, 201):
        print(f"Failed to post simulation: {resp.status_code} {resp.text}", flush=True)
        continue
        
    loc = resp.headers.get("Location", "")
    sim_id = loc.rstrip("/").split("/")[-1] if loc else resp.json().get("id")
    print(f"Sim ID: {sim_id}. Polling for completion...", flush=True)
    
    alpha_id = None
    for poll_idx in range(60):
        time.sleep(4)
        poll_resp = client.get(f"https://api.worldquantbrain.com/simulations/{sim_id}", headers=headers)
        if poll_resp.status_code != 200:
            continue
        pdata = poll_resp.json()
        alpha_id = pdata.get("alpha") or pdata.get("alpha_id")
        status = pdata.get("status")
        progress = pdata.get("progress", 0.0)
        print(f"  Poll [{poll_idx}]: status={status}, progress={progress}, alpha_id={alpha_id}", flush=True)
        if status == "COMPLETE" or alpha_id or progress == 1.0:
            break
            
    if not alpha_id:
        print(f"[{cid}] Simulation did not produce Alpha ID", flush=True)
        continue

    # Get Alpha Details
    aresp = client.get(f"https://api.worldquantbrain.com/alphas/{alpha_id}", headers=headers)
    if aresp.status_code != 200:
        print(f"[{cid}] Failed to fetch alpha details for {alpha_id}", flush=True)
        continue
        
    adata = aresp.json()
    stage = adata.get("stage")
    is_metrics = adata.get("is", {})
    sharpe = is_metrics.get("sharpe", 0.0)
    fitness = is_metrics.get("fitness", 0.0)
    turnover = is_metrics.get("turnover", 0.0)
    checks = is_metrics.get("checks", [])
    failed_checks = [c.get("name") for c in checks if c.get("result") == "FAIL"]
    
    print(f"[{cid}] Simulation result -> AlphaID: {alpha_id}, Stage: {stage}, Sharpe: {sharpe}, Fitness: {fitness}, Turnover: {turnover}", flush=True)
    print(f"[{cid}] Failed WQ checks: {failed_checks}", flush=True)
    
    if stage == "OS":
        print(f"[{cid}] Alpha {alpha_id} already submitted (stage OS)!", flush=True)
        submitted.append({"candidate_id": cid, "alpha_id": alpha_id, "stage": "OS", "sharpe": sharpe, "fitness": fitness, "turnover": turnover, "expression": expr})
        continue
        
    if len(failed_checks) > 0 or sharpe < 1.25 or fitness < 1.0:
        print(f"[{cid}] Alpha {alpha_id} does not satisfy submittable criteria (Sharpe >= 1.25, Fitness >= 1.0, 0 failed checks)", flush=True)
        continue
        
    # Execute 2-Step Submit
    print(f"[{cid}] Executing 2-Step Submit via BrainDirectApiAdapter for Alpha ID {alpha_id}...", flush=True)
    sub_req = SubmissionRequest(
        candidate_id=cid,
        alpha_id=alpha_id,
        candidate_fingerprint=f"fp-{cid}",
        settings={"region": region, "universe": universe, "delay": str(delay), "decay": str(decay), "neutralization": "SUBINDUSTRY"}
    )
    sub_record = adapter.submit(sub_req)
    print(f"[{cid}] Submit status: {sub_record.status}, stage: {sub_record.stage}", flush=True)
    
    time.sleep(2)
    vresp = client.get(f"https://api.worldquantbrain.com/alphas/{alpha_id}", headers=headers)
    if vresp.status_code == 200:
        vdata = vresp.json()
        vstage = vdata.get("stage")
        print(f"[{cid}] Verified WQ API Stage for {alpha_id}: {vstage}", flush=True)
        if vstage == "OS":
            submitted.append({"candidate_id": cid, "alpha_id": alpha_id, "stage": "OS", "sharpe": sharpe, "fitness": fitness, "turnover": turnover, "expression": expr})
            print(f"SUCCESSFULLY SUBMITTED #{len(submitted)}: Alpha ID {alpha_id}", flush=True)

print("\n==========================================", flush=True)
print(f"SUMMARY: SUBMITTED {len(submitted)} NEW ALPHAS TO STAGE OS", flush=True)
for s in submitted:
    print(f"AlphaID: {s['alpha_id']:10s} | Stage: {s['stage']} | Sharpe: {s['sharpe']:.2f} | Fitness: {s['fitness']:.2f} | Turnover: {s['turnover']:.2f} | Expr: {s['expression']}")

with open("final_3_submitted_alphas.json", "w") as f:
    json.dump(submitted, f, indent=2)
