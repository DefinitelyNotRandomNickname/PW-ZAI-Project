from datetime import datetime, timedelta, timezone

import pytest

from mltracker.models import AccessToken, Admin, Measurement, Sensor, Series

from .conftest import create_sensor, create_series


def test_health_and_security_headers(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/").headers["Content-Security-Policy"]


def test_authentication_and_logout(client, token):
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/sensors", headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/sensors", headers=headers).status_code == 401


def test_series_sensor_and_measurement_lifecycle(client, auth):
    series = create_series(client, auth)
    sensor = create_sensor(client, auth, series["id"])
    timestamp = "2026-01-10T10:00:00Z"

    created = client.post(
        "/api/measurements",
        json={"value": 81.4, "timestamp": timestamp},
        headers={"X-API-Key": sensor["apiKey"]},
    )
    assert created.status_code == 201
    assert created.headers["Location"].startswith("/api/measurements/")
    assert created.get_json()["seriesId"] == series["id"]

    listed = client.get(f"/api/measurements?series={series['id']}").get_json()
    assert [item["value"] for item in listed] == [81.4]

    conflict = client.put(
        f"/api/series/{series['id']}",
        json={"name": "Experiment", "minValue": 0, "maxValue": 50, "color": "#2463eb"},
        headers=auth,
    )
    assert conflict.status_code == 409

    assert client.delete(f"/api/sensors/{sensor['id']}", headers=auth).status_code == 204
    assert client.post(
        "/api/measurements", json={"value": 1}, headers={"X-API-Key": sensor["apiKey"]}
    ).status_code == 401
    assert client.get(created.headers["Location"]).status_code == 200

    assert client.delete(f"/api/series/{series['id']}", headers=auth).status_code == 204
    assert client.get(created.headers["Location"]).status_code == 404


def test_filters_are_inclusive_and_sorted(client, auth):
    series = create_series(client, auth)
    sensor = create_sensor(client, auth, series["id"])
    headers = {"X-API-Key": sensor["apiKey"]}
    for timestamp, value in [
        ("2026-01-10T12:00:00Z", 30),
        ("2026-01-10T10:00:00Z", 10),
        ("2026-01-10T11:00:00Z", 20),
    ]:
        assert client.post(
            "/api/measurements", json={"value": value, "timestamp": timestamp}, headers=headers
        ).status_code == 201

    path = (
        f"/api/measurements?series={series['id']}"
        "&from=2026-01-10T10%3A00%3A00Z&to=2026-01-10T11%3A00%3A00Z"
    )
    assert [item["value"] for item in client.get(path).get_json()] == [10, 20]
    descending = client.get(
        f"/api/measurements?series={series['id']}&sort=-timestamp"
    ).get_json()
    assert [item["value"] for item in descending] == [30, 20, 10]


def test_measurement_validation(client, auth):
    series = create_series(client, auth, maxValue=10)
    sensor = create_sensor(client, auth, series["id"])
    headers = {"X-API-Key": sensor["apiKey"]}

    assert client.post("/api/measurements", json={"value": 11}, headers=headers).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert client.post(
        "/api/measurements", json={"value": 5, "timestamp": future}, headers=headers
    ).status_code == 422
    assert client.post(
        "/api/measurements", data="value=1", headers={**headers, "Content-Type": "text/plain"}
    ).status_code == 415
    assert client.get("/api/series", headers={"Accept": "application/xml"}).status_code == 406


def test_password_change_requires_current_password(client, token):
    headers = {"Authorization": f"Bearer {token}"}
    denied = client.put(
        "/api/auth/password",
        json={"currentPassword": "wrong-password", "newPassword": "new-password"},
        headers=headers,
    )
    assert denied.status_code == 403
    assert client.put(
        "/api/auth/password",
        json={"currentPassword": "test-password", "newPassword": "new-password"},
        headers=headers,
    ).status_code == 204
    assert client.post(
        "/api/auth/login", json={"username": "admin", "password": "new-password"}
    ).status_code == 200


def test_sensor_key_is_only_returned_once(client, auth):
    series = create_series(client, auth)
    sensor = create_sensor(client, auth, series["id"])
    listed = client.get("/api/sensors", headers=auth)
    single = client.get(f"/api/sensors/{sensor['id']}", headers=auth)
    assert sensor["apiKey"] not in listed.get_data(as_text=True)
    assert sensor["apiKey"] not in single.get_data(as_text=True)
    assert "apiKey" not in listed.get_data(as_text=True)


def test_clear_series_command_keeps_admin_account(app, client, auth):
    series = create_series(client, auth)
    sensor = create_sensor(client, auth, series["id"])
    assert client.post(
        "/api/measurements",
        json={"value": 75},
        headers={"X-API-Key": sensor["apiKey"]},
    ).status_code == 201

    result = app.test_cli_runner().invoke(args=["clear-series", "--yes"])

    assert result.exit_code == 0
    assert "Deleted training data: series=1, sensors=1, measurements=1" in result.output
    with app.app_context():
        assert Series.query.count() == 0
        assert Sensor.query.count() == 0
        assert Measurement.query.count() == 0
        assert Admin.query.count() == 1
        assert AccessToken.query.count() == 1


HUGE_ID = 10**30


@pytest.mark.parametrize("resource", ["series", "sensors", "measurements"])
def test_huge_identifiers_are_not_found(client, auth, resource):
    response = client.get(f"/api/{resource}/{HUGE_ID}", headers=auth)
    assert response.status_code == 404
    assert response.content_type == "application/problem+json"


def test_huge_series_references(client, auth):
    listed = client.get(f"/api/measurements?series={HUGE_ID}")
    assert listed.status_code == 200
    assert listed.get_json() == []
    assert client.post(
        "/api/sensors", json={"name": "Sensor", "seriesId": HUGE_ID}, headers=auth
    ).status_code == 422


@pytest.mark.parametrize(
    "body",
    [{"value": 10**400}, {"value": 1, "timestamp": "0001-01-01T00:00:00+14:00"}],
    ids=["value", "timestamp"],
)
def test_overflowing_measurements_are_rejected(client, auth, body):
    series = create_series(client, auth)
    sensor = create_sensor(client, auth, series["id"])
    response = client.post("/api/measurements", json=body, headers={"X-API-Key": sensor["apiKey"]})
    assert response.status_code == 400
    assert client.get(f"/api/measurements?series={series['id']}").get_json() == []


def test_overflowing_time_filter_is_rejected(client):
    assert client.get("/api/measurements?from=0001-01-01T00:00:00%2B14:00").status_code == 400
