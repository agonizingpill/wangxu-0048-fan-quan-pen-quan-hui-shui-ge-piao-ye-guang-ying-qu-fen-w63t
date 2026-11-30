"""Expose scoped alert registration and measured optical frames."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.alerts import AlertInput,alert,create

router=APIRouter(tags=["Measured optical alerts"])


@router.post("/circuits/{code}/cells/{cell}/alerts",status_code=201)
def record(code:str,cell:str,form:AlertInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return create(conn,code,cell,form,actor["username"])


@router.get("/alerts/{code}")
def findings(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        record=alert(conn,code)
        done=conn.execute("SELECT outcome FROM grid_closures WHERE alert_code=%s",(code,)).fetchone()
        return {**record,"state":done["outcome"] if done else "open"}
