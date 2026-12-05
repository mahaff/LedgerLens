"""Runs the existing SQL pipeline in order. No matching / FX logic is duplicated here."""

from uuid import UUID

from .models import DocType, PipelineResult
from .repo import Repo

# Invoice path (default)
INVOICE_STEPS = (
    "match_invoice",
    "check_duplicates",
    "check_anomalies",
    "zatca_check",
    "check_currency",
    "route_invoice",
)
# Credit notes skip three-way match and anomaly rules
CREDIT_NOTE_STEPS = (
    "check_credit_note",
    "check_duplicates",
    "zatca_check",
    "check_currency",
    "route_invoice",
)
# Back-compat alias used by older tests / imports
STEPS = INVOICE_STEPS


def run_pipeline(
    repo: Repo, invoice_id: UUID, *, doc_type: DocType | str | None = None
) -> PipelineResult:
    """Route by doc_type. Idempotent: each SQL step clears its own prior open exceptions."""
    if doc_type is None:
        kind = repo.get_invoice(invoice_id).doc_type or DocType.invoice
    else:
        kind = DocType(doc_type)

    if kind is DocType.credit_note:
        credit_note_issues = repo.check_credit_note(invoice_id)
        duplicates = repo.check_duplicates(invoice_id)
        zatca_issues = repo.zatca_check(invoice_id)
        currency_issues = repo.check_currency(invoice_id)
        route = repo.route_invoice(invoice_id)
        return PipelineResult(
            match_status="skipped",
            match_issues=0,
            duplicates=duplicates,
            anomalies=0,
            zatca_issues=zatca_issues,
            currency_issues=currency_issues,
            credit_note_issues=credit_note_issues,
            route=route,
            doc_type=kind,
        )

    match = repo.match_invoice(invoice_id)
    duplicates = repo.check_duplicates(invoice_id)
    anomalies = repo.check_anomalies(invoice_id)
    zatca_issues = repo.zatca_check(invoice_id)
    currency_issues = repo.check_currency(invoice_id)
    route = repo.route_invoice(invoice_id)
    return PipelineResult(
        match_status=str(match.get("status", "unknown")),
        match_issues=int(match.get("issues", 0) or 0),
        duplicates=duplicates,
        anomalies=anomalies,
        zatca_issues=zatca_issues,
        currency_issues=currency_issues,
        credit_note_issues=0,
        route=route,
        doc_type=kind,
    )
