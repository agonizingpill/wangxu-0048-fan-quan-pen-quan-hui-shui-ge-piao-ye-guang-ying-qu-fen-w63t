"""Expose grouped reference acceptance, candidate enablement and the ledger."""
from typing import Any

from fastapi import APIRouter, Body, Depends

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import candidates
from domain.signatures import CorrectionInput, CorrectionSubmission

router = APIRouter(tags=["Candidate model acceptance"])


# ---------------------------------------------------------------------------
# Reference samples: list and correction
# ---------------------------------------------------------------------------

@router.get("/spectral-history")
def list_samples(_actor=Depends(allow())):
    with transaction() as conn:
        return conn.execute(
            "SELECT code,vertical,horizontal,red,nir,roughness,class,source_group "
            "FROM spectral_examples ORDER BY code",
        ).fetchall()


@router.patch("/spectral-history/{code}")
@router.put("/spectral-history/{code}")
def correct_history(code: str, form: CorrectionInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.correct_sample(conn, code, form.changes(), actor["username"])


@router.post("/spectral-history/{code}/correction", status_code=201)
@router.post("/spectral-history/{code}/update", status_code=201)
@router.post("/spectral-history/{code}", status_code=201)
def correct_history_action(code: str, form: CorrectionInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.correct_sample(conn, code, form.changes(), actor["username"])


@router.patch("/spectral-examples/{code}")
@router.put("/spectral-examples/{code}")
def correct_example(code: str, form: CorrectionInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.correct_sample(conn, code, form.changes(), actor["username"])


@router.post("/spectral-corrections", status_code=201)
def submit_correction(form: CorrectionSubmission, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.correct_sample(conn, form.code, form.changes(), actor["username"])


# ---------------------------------------------------------------------------
# Candidate models and acceptance reports
# ---------------------------------------------------------------------------

@router.post("/candidate-models", status_code=201)
@router.post("/model-candidates", status_code=201)
@router.post("/model-acceptances", status_code=201)
@router.post("/spectral-acceptances", status_code=201)
@router.post("/acceptances", status_code=201)
@router.post("/acceptance-runs", status_code=201)
@router.post("/candidates", status_code=201)
def create_candidate(form: candidates.CandidateCreate,
                     actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        return candidates.create_candidate(conn, form, actor["username"])


@router.get("/candidate-models")
@router.get("/model-candidates")
@router.get("/candidates")
def list_candidates(_actor=Depends(allow())):
    with transaction() as conn:
        rows = conn.execute("SELECT code,name,status,split_seed,train_groups,"
                            "validation_groups,train_rows,created_by,created_at,"
                            "enabled_at,enabled_by,current_acceptance_id "
                            "FROM model_candidates ORDER BY created_at DESC, code DESC",
                            ).fetchall()
        return [candidates.candidate_report(conn, row["code"]) for row in rows]


@router.get("/candidate-models/{code}")
@router.get("/model-candidates/{code}")
@router.get("/candidates/{code}")
def candidate_detail(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return candidates.candidate_report(conn, code)


@router.get("/candidate-models/{code}/acceptance")
@router.get("/model-candidates/{code}/acceptance")
@router.get("/candidates/{code}/acceptance")
@router.get("/acceptances/{code}")
@router.get("/model-acceptances/{code}")
@router.get("/spectral-acceptances/{code}")
def acceptance_report(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return candidates.candidate_report(conn, code)


@router.get("/acceptance-runs/{run_id}")
def acceptance_run(run_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        run = conn.execute("SELECT * FROM acceptance_runs WHERE id=%s", (run_id,)).fetchone()
        if run is None:
            raise DomainError(404, "Acceptance run not found")
        candidate = candidates.get_candidate(conn, run["candidate_code"])
        return candidates.acceptance_report(candidate, run)


@router.post("/acceptance-runs/{run_id}/enable", status_code=201)
def enable_acceptance_run(run_id: int, actor=Depends(allow("admin"))):
    with transaction() as conn:
        run = conn.execute("SELECT * FROM acceptance_runs WHERE id=%s", (run_id,)).fetchone()
        if run is None:
            raise DomainError(404, "Acceptance run not found")
        return candidates.enable_candidate(conn, run["candidate_code"], actor["username"])


@router.post("/candidate-models/{code}/acceptance", status_code=201)
@router.post("/model-candidates/{code}/acceptance", status_code=201)
@router.post("/candidates/{code}/acceptance", status_code=201)
def rerun_acceptance(code: str, actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        return candidates.run_acceptance(conn, code, actor["username"])


@router.post("/candidate-models/{code}/enable", status_code=201)
@router.post("/model-candidates/{code}/enable", status_code=201)
@router.post("/candidates/{code}/enable", status_code=201)
@router.post("/candidates/{code}/activate", status_code=201)
@router.post("/candidates/{code}/promote", status_code=201)
@router.post("/acceptances/{code}/enable", status_code=201)
@router.post("/model-acceptances/{code}/enable", status_code=201)
def enable_candidate(code: str, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.enable_candidate(conn, code, actor["username"])


# ---------------------------------------------------------------------------
# Ledger and ordered combined submission
# ---------------------------------------------------------------------------

@router.get("/model-ledger")
def get_ledger(limit: int = 100, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.ledger_entries(conn, min(max(limit, 1), 500))


@router.post("/model-ledger", status_code=201)
@router.post("/model-governance/submit", status_code=201)
@router.post("/candidate-models/submit", status_code=201)
@router.post("/governance/submit", status_code=201)
def submit_governance(payload: Any = Body(...), actor=Depends(allow("admin"))):
    with transaction() as conn:
        return candidates.submit_ordered(conn, payload, actor["username"])
