"""Record circuit scope, recovery capacity and physical fiducials."""
from typing import Annotated
from pydantic import BaseModel,Field,StringConstraints
from core.errors import DomainError

Ref=Annotated[str,StringConstraints(strip_whitespace=True,pattern=r"^[A-Z0-9-]{3,36}$")]


class CircuitInput(BaseModel):
    code:Ref
    name:str=Field(min_length=3,max_length=96)


class CellInput(BaseModel):
    cell_code:Ref
    marker:Ref
    recovery_cap_g:int=Field(ge=1,le=4000)


def circuit(conn,code):
    row=conn.execute("SELECT * FROM fountain_circuits WHERE code=%s",(code,)).fetchone()
    if not row:
        raise DomainError(404,"Fountain return circuit not found")
    return row


def cell(conn,code,grid):
    row=conn.execute("SELECT * FROM return_cells WHERE circuit_code=%s AND cell_code=%s",(code,grid)).fetchone()
    if not row:
        raise DomainError(404,"Physical return cell not found")
    return row


def add_circuit(conn,body):
    return conn.execute("INSERT INTO fountain_circuits VALUES (%s,%s) RETURNING *",(body.code,body.name)).fetchone()


def add_cell(conn,code,body):
    circuit(conn,code)
    return conn.execute("INSERT INTO return_cells VALUES (%s,%s,%s,%s) RETURNING *",
                        (code,body.cell_code,body.marker,body.recovery_cap_g)).fetchone()
