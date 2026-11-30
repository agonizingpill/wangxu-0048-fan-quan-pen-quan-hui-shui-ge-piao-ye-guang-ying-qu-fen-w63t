"""Capture alert frames for precisely one surveyed return cell."""
from pydantic import Field
from core.errors import DomainError
from domain.circuits import Ref,cell
from domain.signatures import Signal


class AlertInput(Signal):
    code:Ref
    frame_ref:Ref
    glare:float=Field(ge=0,le=1)


def alert(conn,code,*,lock=False):
    sql="SELECT * FROM grid_alerts WHERE code=%s"
    row=conn.execute(sql+(" FOR UPDATE" if lock else ""),(code,)).fetchone()
    if not row:
        raise DomainError(404,"Return-grid alert not found")
    return row


def current(conn,code):
    base=alert(conn,code,lock=True)
    if conn.execute("SELECT 1 FROM grid_closures WHERE alert_code=%s",(code,)).fetchone():
        raise DomainError(409,"This return-grid alert is already closed")
    return base


def create(conn,circuit_code,cell_code,form,actor):
    cell(conn,circuit_code,cell_code)
    return conn.execute(
        "INSERT INTO grid_alerts VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (form.code,circuit_code,cell_code,form.frame_ref,form.vertical,form.horizontal,
         form.red,form.nir,form.roughness,form.glare,actor),
    ).fetchone()
