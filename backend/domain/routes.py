"""Mount the fountain inspection and evidence routes."""
from fastapi import APIRouter
from domain import (
    alert_routes,
    candidate_routes,
    circuit_routes,
    diagnosis_routes,
    field_routes,
)
router=APIRouter()
for section in (circuit_routes,alert_routes,candidate_routes,diagnosis_routes,field_routes):
    router.include_router(section.router)
