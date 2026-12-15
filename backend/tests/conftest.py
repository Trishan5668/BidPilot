import os

os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production-123456"
os.environ["DATABASE_URL"] = "sqlite:///./test_bidpilot.db"
os.environ["FRONTEND_ORIGINS"] = '["http://testserver"]'

import pytest
from fastapi.testclient import TestClient

from app.db.base import Base
from app.db.session import engine
from app.main import app
from app.api.routes.auth import limiter


@pytest.fixture(autouse=True)
def reset_database():
    limiter.reset()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
