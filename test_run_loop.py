import time

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings

s = load_settings()
service = AutonomousRunService(s)

print("Starting run_once...", flush=True)
t0 = time.time()
res = service.run_once()
print(f"[{time.time() - t0:.1f}s] Finished run_once! Status: {res.status}", flush=True)

if res.candidate:
    print(f"Candidate ID: {res.candidate.candidate_id}")
    print(f"Expression: {res.candidate.expression}")

if res.evaluation:
    print(f"Evaluation passed: {res.evaluation.passed}")
    print(f"Rejection reasons: {res.evaluation.rejection_reasons}")
    print(f"Scorecard: {res.evaluation.scorecard}")

if res.submission:
    print(f"Submission status: {res.submission.status}")
    print(f"Alpha ID / External ID: {res.submission.external_id}")
    print(f"Evidence: {res.submission.evidence_refs}")
