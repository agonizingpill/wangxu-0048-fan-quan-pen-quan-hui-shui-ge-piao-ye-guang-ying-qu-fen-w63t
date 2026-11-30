"""Expose no-water confirmation, bounded recovery and final adjudication."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import closures,dry_views,recovery

router=APIRouter(tags=["Physical reconciliation"])


@router.post("/alerts/{code}/dry-view",status_code=201)
def photograph(code:str,form:dry_views.DryInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return dry_views.record(conn,code,form,actor["username"])


@router.get("/alerts/{code}/dry-view")
def compare(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        row=dry_views.view(conn,code)
        if not row:
            raise DomainError(404,"No dry frame was recorded for this alert")
        return row


@router.post("/alerts/{code}/recovery",status_code=201)
def remove(code:str,form:recovery.RecoveryInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return recovery.record(conn,code,form,actor["username"])


@router.post("/alerts/{code}/closure",status_code=201)
def adjudicate(code:str,actor=Depends(allow("admin"))):
    with transaction() as conn:
        return closures.close(conn,code,actor["username"])


@router.get("/alerts/{code}/closure")
def disposition(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return closures.closure(conn,code)
