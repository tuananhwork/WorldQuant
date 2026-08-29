import time

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings

t0 = time.time()
print(f"[{time.time() - t0:.1f}s] Loading settings...", flush=True)
s = load_settings()
print(f"[{time.time() - t0:.1f}s] Creating service...", flush=True)
service = AutonomousRunService(s)

print(f"[{time.time() - t0:.1f}s] Executing run_once...", flush=True)
res = service.run_once()
print(f"[{time.time() - t0:.1f}s] Run completed! Status: {res.status}", flush=True)
if res.candidate:
    print(f"  Candidate: {res.candidate.expression}")
if res.evaluation:
    print(
        f"  Eval passed: {res.evaluation.passed}, "
        f"Rejections: {res.evaluation.rejection_reasons}"
    )
if res.submission:
    print(
        f"  Submission status: {res.submission.status}, "
        f"Alpha ID: {res.submission.external_id}"
    )
