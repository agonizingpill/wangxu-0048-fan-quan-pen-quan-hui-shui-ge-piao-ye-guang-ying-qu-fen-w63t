"""Retain optical model support and whether a no-flow view is mandatory."""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from core.jobs import enqueue
from domain import candidates
from domain.alerts import current
from domain.optical_svm import fit, score_rows


def diagnosis(conn,code,*,required=True):
    row=conn.execute("SELECT * FROM spectral_diagnoses WHERE alert_code=%s",(code,)).fetchone()
    if required and not row:
        raise DomainError(409,"No optical diagnosis for this return-grid alert")
    return row


def queue(conn,code):
    current(conn,code)
    return enqueue(conn,"classify_return_grid",{"code":code})


def _score_on_duty(conn,data):
    """Use the enabled candidate when one exists; otherwise the original model."""
    candidate=candidates.enabled_candidate(conn)
    if candidate is not None:
        rows=candidates.candidate_train_rows(conn,candidate["code"])
        scores,digest,count=score_rows(rows,data)
        return scores,digest,count,"candidate",candidate["code"],candidate["current_acceptance_id"]
    scores,digest,count=fit(conn,data)
    return scores,digest,count,"original",None,None


def calculate(conn,code):
    data=current(conn,code)
    earlier=diagnosis(conn,code,required=False)
    if earlier:
        return earlier
    scores,digest,count,model_source,candidate_code,acceptance_id=_score_on_duty(conn,data)
    predicted=max(scores,key=scores.get)
    ambiguous=data["glare"]>=.80 or scores[predicted]<.79
    return conn.execute(
        "INSERT INTO spectral_diagnoses"
        " (alert_code,label,probabilities,needs_dry_view,training_digest,training_rows,"
        "  model_source,candidate_code,acceptance_id)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (code,predicted,Jsonb(scores),ambiguous,digest,count,
         model_source,candidate_code,acceptance_id),
    ).fetchone()
