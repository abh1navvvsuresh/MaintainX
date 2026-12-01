import os

# The live runtime would attach to the development database; tests build their own.
os.environ["TELEMETRY_RUNTIME_ENABLED"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.database.session import Base, get_db, get_session_factory
from app.main import app
from app.seed import seed

TEST_PASSWORD = "test-only-password"


@pytest.fixture(scope="session")
def session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        seed(db, TEST_PASSWORD)
    return factory


@pytest.fixture(autouse=True)
def isolate_knowledge(session_factory, tmp_path, monkeypatch):
    """No test may write to the development vector store or knowledge folders."""
    from app.rag.index import KnowledgeIndex, get_index
    from app.services import knowledge as knowledge_service

    class KeywordIndex(KnowledgeIndex):
        def _dense(self):
            self._dense_error = "disabled in tests"
            return None

        def _cross_encoder(self):
            self._rerank_error = "disabled in tests"
            return None

    for name, sub in (("CORPUS_DIR", "corpus"), ("UPLOAD_DIR", "uploads"), ("RECORDS_DIR", "records")):
        monkeypatch.setattr(knowledge_service, name, tmp_path / sub)
    app.dependency_overrides[get_index] = lambda: KeywordIndex(session_factory, ":memory:")
    yield


@pytest.fixture()
def client(session_factory):
    def _get_db():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    routes.login_limiter.reset()
    app.state.api_limiter.reset()
    with TestClient(app) as test_client:
        yield test_client
    for key in [k for k in app.dependency_overrides if k.__name__ != "get_index"]:
        del app.dependency_overrides[key]


@pytest.fixture()
def db(session_factory):
    with session_factory() as session:
        yield session


def login(client: TestClient, email: str, password: str = TEST_PASSWORD) -> dict[str, str]:
    """Sign in and return an Authorization header; clears the session cookie so each
    request is authenticated only by the header it sends."""
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture(scope="session", autouse=True)
def never_opens_development_stores():
    """Guard: the process-wide knowledge index (development vector store) must stay unopened."""
    yield
    from app.rag import index as index_module

    assert index_module._index is None, "a test opened the development knowledge index"
