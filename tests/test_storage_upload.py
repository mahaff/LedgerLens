"""Storage upload treats content-addressed duplicates as success when exist_ok."""

from ledgerlens.repo import Repo, RepoError


class _FakeStorage:
    def from_(self, _bucket):
        return self

    def upload(self, path, data, opts):
        raise Exception(
            "{'statusCode': 409, 'error': Duplicate, 'message': The resource already exists}"
        )


class _FakeClient:
    storage = _FakeStorage()


def test_upload_exist_ok_swallows_storage_409():
    assert Repo(_FakeClient()).upload_file(
        "b", "u/hash.pdf", b"x", "application/pdf", exist_ok=True
    ) == "u/hash.pdf"


def test_upload_without_exist_ok_raises():
    try:
        Repo(_FakeClient()).upload_file("b", "u/hash.pdf", b"x", "application/pdf")
    except RepoError as exc:
        assert "409" in exc.message or "already exists" in exc.message
        return
    raise AssertionError("expected RepoError")
