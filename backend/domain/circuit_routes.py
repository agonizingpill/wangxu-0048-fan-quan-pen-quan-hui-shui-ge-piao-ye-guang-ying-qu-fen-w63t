"""Expose return-grid mapping and physical recovery envelopes."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.circuits import CellInput,CircuitInput,add_cell,add_circuit,circuit

router=APIRouter(tags=["Return circuits"])


@router.post("/circuits",status_code=201)
def create(form:CircuitInput,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_circuit(conn,form)


@router.get("/circuits/{code}")
def map_grid(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return {**circuit(conn,code),"cells":conn.execute(
            "SELECT * FROM return_cells WHERE circuit_code=%s ORDER BY cell_code",(code,)).fetchall()}


@router.post("/circuits/{code}/cells",status_code=201)
def establish(code:str,form:CellInput,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_cell(conn,code,form)
