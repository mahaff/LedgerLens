"""LedgerLens API. Run: uvicorn backend.app.main:app --reload"""

from fastapi import FastAPI

from .routers import invoices, matching

app = FastAPI(title="LedgerLens API", version="0.1.0")
app.include_router(invoices.router)
app.include_router(matching.router)


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}
