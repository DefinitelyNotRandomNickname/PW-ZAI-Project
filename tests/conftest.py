import pytest

from mltracker import create_app
from mltracker.extensions import db, password_hasher
from mltracker.models import Admin


@pytest.fixture
def app(tmp_path):
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
            "TOKEN_TTL_SECONDS": 3600,
        }
    )
    with application.app_context():
        db.create_all()
        db.session.add(Admin(username="admin", password_hash=password_hasher.hash("test-password")))
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def token(client):
    response = client.post(
        "/api/auth/login", json={"username": "admin", "password": "test-password"}
    )
    return response.get_json()["accessToken"]


@pytest.fixture
def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create_series(client, auth, **overrides):
    data = {
        "name": "Experiment",
        "minValue": 0,
        "maxValue": 100,
        "color": "#2463eb",
        **overrides,
    }
    return client.post("/api/series", json=data, headers=auth).get_json()


def create_sensor(client, auth, series_id):
    return client.post(
        "/api/sensors",
        json={"name": "Training process", "seriesId": series_id},
        headers=auth,
    ).get_json()
