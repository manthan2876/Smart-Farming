from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.endpoints.predict import _public_result
from app.core import get_session
from app.models.user import User
from app.main import app


class FakeSession:
    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass

    def commit(self) -> None:
        pass

    def get(self, model, ident):
        if hasattr(model, "__name__") and model.__name__ == "User":
            return User(id=ident, role="admin" if "admin" in str(ident) else "farmer", password_hash="pw")
        return None

    def query(self, *args):
        class FakeQuery:
            def filter(self, *args, **kwargs):
                return self

            def group_by(self, *args, **kwargs):
                return self

            def scalar(self):
                return 0

            def all(self):
                return []

            def first(self):
                return None

        return FakeQuery()


import pytest


@pytest.fixture(autouse=True)
def _override_session():
    prev = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = FakeSession
    yield
    if prev is not None:
        app.dependency_overrides[get_session] = prev
    else:
        app.dependency_overrides.pop(get_session, None)


def test_health_and_crops() -> None:
    client = TestClient(app)

    assert client.get("/health").json()["status"] == "ok"
    assert client.head("/health").status_code == 200
    assert client.head("/ready").status_code == 200
    assert client.get("/api/v1/health").json()["status"] == "ok"
    response = client.get("/crops")

    assert response.status_code == 200
    assert "Tomato" in response.json()["crops"]
    versioned_response = client.get("/api/v1/crops")
    assert versioned_response.status_code == 200
    assert versioned_response.json() == response.json()


def test_openapi_documents_only_versioned_routes() -> None:
    schema = app.openapi()

    assert "/api/v1/health" in schema["paths"]
    assert "/api/v1/predict" in schema["paths"]
    assert "/health" not in schema["paths"]
    assert "/predict" not in schema["paths"]


def test_public_result_serialization() -> None:
    result = {
        "request_id": "request-1",
        "user": {"user_id": "farmer-1", "language": "English"},
        "image": {
            "raw_path": "uploads/image.jpg",
            "processed_path": "processed/image.jpg",
            "leaf_crop": SimpleNamespace(tolist=lambda: [[1]]),
        },
        "crop": {"label": "Tomato", "confidence": 0.9},
        "disease": {"label": "Healthy", "confidence": 0.8, "model_used": "tomato"},
        "severity": {"percent": 0.0, "affected_area": 0.0, "bucket": "low"},
        "pests": [],
        "pest_classification": {},
        "weather": {"status": "failed"},
        "recommendation": {"fertilizer": "None"},
        "notes": [],
        "status": {"preprocessing": "completed"},
        "_disease_model_cfg": {"path": "secret"},
    }

    body = _public_result(result)
    assert "leaf_crop" not in body["image"]
    assert "_disease_model_cfg" not in body
    assert body["crop"]["label"] == "Tomato"


def test_predict_requires_temporary_identity() -> None:
    response = TestClient(app).post(
        "/predict",
        files={"file": ("leaf.jpg", b"image", "image/jpeg")},
    )

    assert response.status_code == 401


def test_feedback_schema_requires_prediction_id() -> None:
    response = TestClient(app).post(
        "/feedback",
        headers={"X-User-ID": "farmer-1"},
        json={"is_correct": True},
    )

    assert response.status_code == 422


def test_weather_endpoint() -> None:
    client = TestClient(app)
    response = client.get(
        "/weather?lat=22.5726&lon=88.3639",
        headers={"X-User-ID": "farmer-1"},
    )
    assert response.status_code == 200
    assert "temperature_celsius" in response.json()


def test_admin_metrics_endpoint() -> None:
    client = TestClient(app)
    response = client.get(
        "/admin/metrics",
        headers={"X-User-ID": "admin-1"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "total_users" in data
    assert "processing_duration" in data
    assert "failures" in data
    assert "expert_metrics" in data


def test_production_settings_clamp_debug_and_enforce_ssl() -> None:
    from app.core.config import Settings
    from app.core.session import get_db_connect_args

    prod = Settings(
        ENVIRONMENT="production",
        DEBUG=True,
        SECRET_KEY="a" * 32,
        JWT_SECRET_KEY="b" * 32,
    )
    assert prod.DEBUG is False

    remote_args = get_db_connect_args("postgresql://postgres:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres")
    assert remote_args.get("sslmode") == "require"

    local_args = get_db_connect_args("postgresql://postgres:pw@localhost:5432/postgres")
    assert "sslmode" not in local_args


def test_init_db_handle_new_user_is_hardened() -> None:
    import inspect
    from app.core import init_db

    src = inspect.getsource(init_db.initialize_database)
    assert "SET search_path = ''" in src
    assert "raw_app_meta_data->>'role'" in src
    assert "raw_user_meta_data->>'role'" not in src


def test_rls_migration_and_sql_cover_all_public_tables(monkeypatch) -> None:
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace

    backend_dir = Path(__file__).resolve().parents[1]
    mig_path = backend_dir / "alembic" / "versions" / "0004_enable_rls.py"
    spec = importlib.util.spec_from_file_location("mig_0004_enable_rls", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    executed: list[str] = []
    fake_bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    monkeypatch.setattr(mod.op, "get_bind", lambda: fake_bind)
    monkeypatch.setattr(mod.op, "execute", lambda sql: executed.append(str(sql)))
    monkeypatch.setattr(mod, "_has_service_role", lambda _bind: True)
    monkeypatch.setattr(mod, "_public_tables", lambda _bind: ["alembic_version", "farms", "users"])

    mod.upgrade()
    assert 'ALTER TABLE public."alembic_version" ENABLE ROW LEVEL SECURITY;' in executed
    assert 'ALTER TABLE public."users" ENABLE ROW LEVEL SECURITY;' in executed
    assert any(
        'CREATE POLICY "service_role_full_access" ON public."users" FOR ALL TO service_role' in stmt
        for stmt in executed
    )

    executed.clear()
    mod.downgrade()
    assert 'DROP POLICY IF EXISTS "service_role_full_access" ON public."users";' in executed
    assert 'ALTER TABLE public."users" DISABLE ROW LEVEL SECURITY;' in executed

    sql_text = (backend_dir / "scripts" / "setup_supabase_auth.sql").read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in sql_text
    assert "schemaname = 'public'" in sql_text



