"""Run durable RBF classification from physical return-grid frames."""
from core.errors import DomainError
from domain.diagnoses import calculate


def run(conn,kind,payload):
    if kind=="classify_return_grid":
        return calculate(conn,payload["code"])
    raise DomainError(422,"Unknown return-grid worker task")
