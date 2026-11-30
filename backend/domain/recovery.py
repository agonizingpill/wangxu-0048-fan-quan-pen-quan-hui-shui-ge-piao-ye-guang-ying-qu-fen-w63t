"""Scope physical leaf recovery to the originally diagnosed grate."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain.alerts import current
from domain.circuits import Ref,cell
from domain.diagnoses import diagnosis
from domain.dry_views import view
from domain.signatures import Label


class RecoveryInput(BaseModel):
    cell_code:Ref
    weighed_grams:int=Field(ge=1,le=4000)
    after_photo:Ref


def recovery(conn,code):
    return conn.execute("SELECT * FROM local_recoveries WHERE alert_code=%s",(code,)).fetchone()


def leaf_present(conn,code,report):
    dry=view(conn,code)
    if report["needs_dry_view"] and not dry:
        raise DomainError(409,"Ambiguous reflection requires physical no-water proof")
    return dry["leaves_visible"] if dry else report["label"]==Label.LEAF


def record(conn,code,form,actor):
    alert=current(conn,code)
    report=diagnosis(conn,code)
    bounds=cell(conn,alert["circuit_code"],alert["cell_code"])
    if form.cell_code!=alert["cell_code"] or form.weighed_grams>bounds["recovery_cap_g"]:
        raise DomainError(409,"Recovery must stay within the measured alert cell and its weight cap")
    if not leaf_present(conn,code,report):
        raise DomainError(409,"Shadow-only alert has no verified debris to recover")
    return conn.execute(
        "INSERT INTO local_recoveries VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (code,form.cell_code,form.weighed_grams,form.after_photo,actor),
    ).fetchone()
