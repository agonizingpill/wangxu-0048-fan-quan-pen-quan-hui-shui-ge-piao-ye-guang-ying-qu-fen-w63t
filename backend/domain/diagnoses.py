"""Retain optical model support and whether a no-flow view is mandatory."""
from psycopg.types.json import Jsonb
from core.errors import DomainError
from core.jobs import enqueue
from domain.alerts import current
from domain.optical_svm import fit


def diagnosis(conn,code,*,required=True):
    row=conn.execute("SELECT * FROM spectral_diagnoses WHERE alert_code=%s",(code,)).fetchone()
    if required and not row:
        raise DomainError(409,"No optical diagnosis for this return-grid alert")
    return row


def queue(conn,code):
    current(conn,code)
    return enqueue(conn,"classify_return_grid",{"code":code})


def calculate(conn,code):
    data=current(conn,code)
    earlier=diagnosis(conn,code,required=False)
    if earlier:
        return earlier
    scores,digest,count=fit(conn,data)
    predicted=max(scores,key=scores.get)
    ambiguous=data["glare"]>=.80 or scores[predicted]<.79
    return conn.execute(
        "INSERT INTO spectral_diagnoses VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code,predicted,Jsonb(scores),ambiguous,digest,count),
    ).fetchone()
