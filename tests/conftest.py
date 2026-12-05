from typing import Any


class FakeResponse:
    def __init__(self, data: Any) -> None:
        self.data = data


class FakeCall:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    def execute(self) -> FakeResponse:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return FakeResponse(self.outcome)


class FakeClient:
    """Stands in for supabase.Client; only .rpc is needed for the SQL-pipeline wiring."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def rpc(self, name: str, params: dict[str, Any]) -> FakeCall:
        self.calls.append((name, params))
        return FakeCall(self.responses.get(name))
