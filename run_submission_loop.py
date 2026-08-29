import sqlite3
import time

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings


def get_submitted_count(conn):
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT count(*) FROM submission_operations WHERE status='SUCCEEDED'"
    ).fetchone()
    return row[0] if row else 0


def get_submitted_details(conn):
    cursor = conn.cursor()
    return cursor.execute(
        (
            "SELECT operation_key, candidate_id, external_id, created_at "
            "FROM submission_operations WHERE status='SUCCEEDED'"
        )
    ).fetchall()


settings = load_settings()
service = AutonomousRunService(settings)
conn = sqlite3.connect(".local/brain-research.db")

initial_count = get_submitted_count(conn)
print("==================================================", flush=True)
print(f"Initial Submitted Alphas Count in DB: {initial_count}/3", flush=True)
print("==================================================", flush=True)

if initial_count >= 3:
    print("Goal already achieved!", flush=True)
else:
    for i in range(1, 15):
        current_count = get_submitted_count(conn)
        print(
            f"--- Starting Loop Iteration {i} "
            f"(Progress: {current_count}/3 submitted) ---",
            flush=True,
        )
        if current_count >= 3:
            print(
                f"SUCCESS: Reached target of {current_count} submitted alphas!",
                flush=True,
            )
            break

        try:
            res = service.run_once()
            print(f"Iteration {i} finished. Status: {res.status}", flush=True)
            if res.candidate:
                print(f"  Alpha Candidate: {res.candidate.candidate_id}", flush=True)
                print(f"  Expression: {res.candidate.expression}", flush=True)
            if res.evaluation:
                print(f"  Evaluation Passed: {res.evaluation.passed}", flush=True)
                if res.evaluation.rejection_reasons:
                    print(
                        f"  Rejection Reasons: {res.evaluation.rejection_reasons}",
                        flush=True,
                    )
                if res.evaluation.scorecard:
                    print(
                        f"  Metrics -> Sharpe: "
                        f"{res.evaluation.scorecard.get('sharpe')}, "
                        f"Turnover: {res.evaluation.scorecard.get('turnover')}, "
                        f"Fitness: {res.evaluation.scorecard.get('fitness')}",
                        flush=True,
                    )
            if res.submission:
                print(f"  Submission Status: {res.submission.status}", flush=True)
                print(f"  External Alpha ID: {res.submission.external_id}", flush=True)
        except Exception as exc:
            print(f"Iteration {i} encountered error: {exc}", flush=True)

        time.sleep(2)

final_count = get_submitted_count(conn)
print("==================================================", flush=True)
print(f"FINAL SUBMITTED ALPHAS COUNT: {final_count}", flush=True)
details = get_submitted_details(conn)
for idx, d in enumerate(details, 1):
    print(
        f"  {idx}. Alpha ID: {d[2]} | Candidate: {d[1]} | Submitted at: {d[3]}",
        flush=True,
    )
print("==================================================", flush=True)
