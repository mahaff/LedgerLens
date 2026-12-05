from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from ledgerlens.models import Role
from ledgerlens.repo import RepoError

from ..deps import Principal, get_principal
from ..schemas import MatchReport
from ..services.matching import run_match

router = APIRouter(prefix="/invoices", tags=["matching"])

# Matches the RLS rule for invoice updates: only AP clerks and admins can change invoices.
MATCH_ROLES = {Role.ap_clerk, Role.admin}


@router.post("/{invoice_id}/match", response_model=MatchReport)
def match_invoice_endpoint(
    invoice_id: UUID, principal: Principal = Depends(get_principal)
) -> MatchReport:
    if principal.profile.role not in MATCH_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "role_cannot_match")
    try:
        return run_match(principal.repo, invoice_id)
    except RepoError as exc:
        if exc.code == "PGRST116" or "Invoice not found" in exc.message:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "invoice_not_found") from exc
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "database_error") from exc
