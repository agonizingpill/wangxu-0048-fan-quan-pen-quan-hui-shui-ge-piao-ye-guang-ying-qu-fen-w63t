"""Collect same-cell visual confirmation from a witnessed no-flow interval."""
from pydantic import BaseModel
from core.errors import DomainError
from domain.alerts import current
from domain.circuits import Ref,cell


class DryInput(BaseModel):
    physical_marker:Ref
    no_flow_ref:Ref
    photograph_ref:Ref
    water_absent:bool
    leaves_visible:bool


def view(conn,code):
    return conn.execute("SELECT * FROM dry_views WHERE alert_code=%s",(code,)).fetchone()


def record(conn,code,form,actor):
    base=current(conn,code)
    target=cell(conn,base["circuit_code"],base["cell_code"])
    if form.physical_marker!=target["marker"] or not form.water_absent:
        raise DomainError(409,"The same physical cell needs a verified no-water photograph")
    if conn.execute("SELECT 1 FROM local_recoveries WHERE alert_code=%s", (code,)).fetchone():
        raise DomainError(409, "A no-water comparison must be recorded before local recovery")
    return conn.execute(
        "INSERT INTO dry_views(alert_code,physical_marker,no_flow_ref,photograph_ref,leaves_visible,recorded_by) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code,form.physical_marker,form.no_flow_ref,form.photograph_ref,form.leaves_visible,actor),
    ).fetchone()
