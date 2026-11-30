"""Expose supervised spectral examples and asynchronous grid diagnosis."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.diagnoses import diagnosis,queue
from domain.signatures import SampleInput,add_example

router=APIRouter(tags=["Spectral comparison"])


@router.post("/spectral-history",status_code=201)
def baseline(form:SampleInput,_actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_example(conn,form)


@router.post("/alerts/{code}/diagnosis",status_code=202)
def model(code:str,_actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return {"job":queue(conn,code)}


@router.get("/alerts/{code}/diagnosis")
def view(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return diagnosis(conn,code)
