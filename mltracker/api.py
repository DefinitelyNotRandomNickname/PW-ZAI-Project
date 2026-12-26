import hashlib
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from argon2.exceptions import InvalidHashError, VerifyMismatchError
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import func
from werkzeug.exceptions import BadRequest

from .extensions import db, password_hasher
from .models import AccessToken, Admin, Measurement, Sensor, Series


api = Blueprint("api", __name__)
MAX_DB_INTEGER = 2**63 - 1
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
JSON_ENDPOINTS = {
    "api.login",
    "api.change_password",
    "api.create_series",
    "api.update_series",
    "api.create_sensor",
    "api.create_measurement",
}


class APIError(Exception):
    def __init__(self, status, title, detail=None, errors=None):
        self.status = status
        self.title = title
        self.detail = detail
        self.errors = errors
        super().__init__(detail or title)


def problem_response(status, title, detail=None, errors=None):
    body = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "instance": request.path,
    }
    if detail:
        body["detail"] = detail
    if errors:
        body["errors"] = errors
    response = jsonify(body)
    response.status_code = status
    response.content_type = "application/problem+json"
    return response


@api.before_request
def validate_representation():
    accept = request.headers.get("Accept")
    if accept and request.accept_mimetypes.best_match(["application/json", "application/problem+json"]) is None:
        raise APIError(406, "Not Acceptable", "Only JSON responses are available")
    if request.endpoint in JSON_ENDPOINTS and not request.is_json:
        raise APIError(415, "Unsupported Media Type", "Request body must be application/json")


def json_body():
    try:
        value = request.get_json()
    except BadRequest as error:
        raise APIError(400, "Bad Request", "Malformed JSON document") from error
    if not isinstance(value, dict):
        raise APIError(400, "Bad Request", "JSON body must be an object")
    return value


def field_error(field, message, status=400):
    raise APIError(status, "Validation failed", "Request data is invalid", [{"field": field, "message": message}])


def required_string(data, field, max_length):
    value = data.get(field)
    if not isinstance(value, str):
        field_error(field, "must be a string")
    value = value.strip()
    if not value:
        field_error(field, "must not be empty")
    if len(value) > max_length:
        field_error(field, f"must have at most {max_length} characters")
    return value


def number_field(data, field):
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        field_error(field, "must be a finite number")
    try:
        number = float(value)
    except OverflowError:
        number = math.inf
    if not math.isfinite(number):
        field_error(field, "must be a finite number")
    return number


def integer_field(data, field):
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        field_error(field, "must be an integer")
    return value


def find_by_id(model, item_id):
    # Larger integers do not fit in a database column, so such a row cannot exist.
    if abs(item_id) > MAX_DB_INTEGER:
        return None
    return db.session.get(model, item_id)


def parse_datetime(value, field="timestamp"):
    if not isinstance(value, str):
        field_error(field, "must be an ISO 8601 date-time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise APIError(
            400,
            "Validation failed",
            "Request data is invalid",
            [{"field": field, "message": "must be an ISO 8601 date-time"}],
        ) from error
    if parsed.tzinfo is None:
        field_error(field, "must include a time zone")
    try:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    except OverflowError:
        field_error(field, "is outside the supported date range")


def isoformat(value):
    return value.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def series_json(series):
    return {
        "id": series.id,
        "name": series.name,
        "minValue": series.min_value,
        "maxValue": series.max_value,
        "color": series.color,
        "icon": series.icon,
        "unit": series.unit,
    }


def sensor_json(sensor):
    return {
        "id": sensor.id,
        "name": sensor.name,
        "seriesId": sensor.series_id,
        "createdAt": isoformat(sensor.created_at),
        "lastMeasurementAt": isoformat(sensor.last_measurement_at) if sensor.last_measurement_at else None,
    }


def measurement_json(measurement):
    result = {
        "id": measurement.id,
        "seriesId": measurement.series_id,
        "value": measurement.value,
        "timestamp": isoformat(measurement.timestamp),
    }
    if measurement.sensor_id is not None:
        result["sensorId"] = measurement.sensor_id
    return result


def parse_series_input(data):
    name = required_string(data, "name", 100)
    min_value = number_field(data, "minValue")
    max_value = number_field(data, "maxValue")
    if min_value >= max_value:
        field_error("minValue", "must be lower than maxValue", 422)
    color = data.get("color")
    if not isinstance(color, str) or not COLOR_RE.fullmatch(color):
        field_error("color", "must have the #RRGGBB format")

    icon = data.get("icon")
    if icon is not None and (not isinstance(icon, str) or len(icon) > 30):
        field_error("icon", "must be null or a string up to 30 characters")
    unit = data.get("unit")
    if unit is not None and (not isinstance(unit, str) or len(unit) > 20):
        field_error("unit", "must be null or a string up to 20 characters")
    return name, min_value, max_value, color, icon or None, unit or None


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def require_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise APIError(401, "Unauthorized", "A valid Bearer token is required")
        record = AccessToken.query.filter_by(token_hash=token_digest(token)).first()
        if not record or record.expires_at <= utcnow():
            if record:
                db.session.delete(record)
                db.session.commit()
            raise APIError(401, "Unauthorized", "Token is invalid or expired")
        g.access_token = record
        g.admin = record.admin
        return view(*args, **kwargs)

    return wrapped


@api.get("/health")
def health():
    return jsonify(status="ok")


@api.post("/auth/login")
def login():
    data = json_body()
    username = required_string(data, "username", 100)
    password = data.get("password")
    if not isinstance(password, str):
        field_error("password", "must be a string")
    admin = Admin.query.filter_by(username=username).first()
    try:
        verified = admin is not None and password_hasher.verify(admin.password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        verified = False
    if not verified:
        raise APIError(401, "Unauthorized", "Invalid username or password")
    if password_hasher.check_needs_rehash(admin.password_hash):
        admin.password_hash = password_hasher.hash(password)

    raw_token = secrets.token_urlsafe(32)
    ttl = current_app.config["TOKEN_TTL_SECONDS"]
    db.session.add(
        AccessToken(
            token_hash=token_digest(raw_token),
            admin=admin,
            expires_at=utcnow() + timedelta(seconds=ttl),
        )
    )
    db.session.commit()
    return jsonify(accessToken=raw_token, tokenType="Bearer", expiresIn=ttl)


@api.post("/auth/logout")
@require_admin
def logout():
    db.session.delete(g.access_token)
    db.session.commit()
    return "", 204


@api.put("/auth/password")
@require_admin
def change_password():
    data = json_body()
    current_password = data.get("currentPassword")
    new_password = data.get("newPassword")
    if not isinstance(current_password, str):
        field_error("currentPassword", "must be a string")
    if not isinstance(new_password, str):
        field_error("newPassword", "must be a string")
    if len(new_password) < 8:
        field_error("newPassword", "must have at least 8 characters", 422)
    try:
        password_hasher.verify(g.admin.password_hash, current_password)
    except (VerifyMismatchError, InvalidHashError) as error:
        raise APIError(403, "Forbidden", "Current password is incorrect") from error
    g.admin.password_hash = password_hasher.hash(new_password)
    AccessToken.query.filter(AccessToken.admin_id == g.admin.id, AccessToken.id != g.access_token.id).delete()
    db.session.commit()
    return "", 204


@api.get("/series")
def list_series():
    return jsonify([series_json(item) for item in Series.query.order_by(Series.id).all()])


@api.post("/series")
@require_admin
def create_series():
    values = parse_series_input(json_body())
    item = Series(
        name=values[0], min_value=values[1], max_value=values[2],
        color=values[3], icon=values[4], unit=values[5],
    )
    db.session.add(item)
    db.session.commit()
    response = jsonify(series_json(item))
    response.status_code = 201
    response.headers["Location"] = f"/api/series/{item.id}"
    return response


@api.get("/series/<int:series_id>")
def get_series(series_id):
    item = find_by_id(Series, series_id)
    if not item:
        raise APIError(404, "Not Found", "Series does not exist")
    return jsonify(series_json(item))


@api.put("/series/<int:series_id>")
@require_admin
def update_series(series_id):
    item = find_by_id(Series, series_id)
    if not item:
        raise APIError(404, "Not Found", "Series does not exist")
    values = parse_series_input(json_body())
    current_min, current_max = db.session.query(
        func.min(Measurement.value), func.max(Measurement.value)
    ).filter(Measurement.series_id == series_id).one()
    if current_min is not None and (current_min < values[1] or current_max > values[2]):
        raise APIError(409, "Conflict", "New range does not include all existing measurements")
    item.name, item.min_value, item.max_value, item.color, item.icon, item.unit = values
    db.session.commit()
    return jsonify(series_json(item))


@api.delete("/series/<int:series_id>")
@require_admin
def delete_series(series_id):
    item = find_by_id(Series, series_id)
    if not item:
        raise APIError(404, "Not Found", "Series does not exist")
    db.session.delete(item)
    db.session.commit()
    return "", 204


@api.get("/sensors")
@require_admin
def list_sensors():
    return jsonify([sensor_json(item) for item in Sensor.query.order_by(Sensor.id).all()])


@api.post("/sensors")
@require_admin
def create_sensor():
    data = json_body()
    name = required_string(data, "name", 100)
    series_id = integer_field(data, "seriesId")
    series = find_by_id(Series, series_id)
    if not series:
        field_error("seriesId", "series does not exist", 422)
    raw_key = secrets.token_urlsafe(32)
    item = Sensor(name=name, series=series, api_key_hash=token_digest(raw_key))
    db.session.add(item)
    db.session.commit()
    body = sensor_json(item)
    body["apiKey"] = raw_key
    response = jsonify(body)
    response.status_code = 201
    response.headers["Location"] = f"/api/sensors/{item.id}"
    return response


@api.get("/sensors/<int:sensor_id>")
@require_admin
def get_sensor(sensor_id):
    item = find_by_id(Sensor, sensor_id)
    if not item:
        raise APIError(404, "Not Found", "Sensor does not exist")
    return jsonify(sensor_json(item))


@api.delete("/sensors/<int:sensor_id>")
@require_admin
def delete_sensor(sensor_id):
    item = find_by_id(Sensor, sensor_id)
    if not item:
        raise APIError(404, "Not Found", "Sensor does not exist")
    db.session.delete(item)
    db.session.commit()
    return "", 204


@api.get("/measurements")
def list_measurements():
    query = Measurement.query
    series_param = request.args.get("series")
    if series_param:
        try:
            series_ids = [int(value) for value in series_param.split(",") if value]
        except ValueError as error:
            raise APIError(400, "Bad Request", "series must contain comma-separated identifiers") from error
        if not series_ids:
            raise APIError(400, "Bad Request", "series must not be empty")
        series_ids = [value for value in series_ids if abs(value) <= MAX_DB_INTEGER]
        query = query.filter(Measurement.series_id.in_(series_ids))

    if request.args.get("from"):
        query = query.filter(Measurement.timestamp >= parse_datetime(request.args["from"], "from"))
    if request.args.get("to"):
        query = query.filter(Measurement.timestamp <= parse_datetime(request.args["to"], "to"))

    sort = request.args.get("sort", "timestamp")
    if sort not in {"timestamp", "-timestamp"}:
        raise APIError(400, "Bad Request", "sort must be timestamp or -timestamp")
    order = Measurement.timestamp.desc() if sort.startswith("-") else Measurement.timestamp.asc()

    try:
        limit = int(request.args.get("limit", "1000"))
    except ValueError as error:
        raise APIError(400, "Bad Request", "limit must be an integer") from error
    if not 1 <= limit <= 10000:
        raise APIError(400, "Bad Request", "limit must be between 1 and 10000")

    items = query.order_by(order, Measurement.id.asc()).limit(limit).all()
    return jsonify([measurement_json(item) for item in items])


@api.post("/measurements")
def create_measurement():
    raw_key = request.headers.get("X-API-Key")
    if not raw_key:
        raise APIError(401, "Unauthorized", "A valid sensor API key is required")
    sensor = Sensor.query.filter_by(api_key_hash=token_digest(raw_key)).first()
    if not sensor:
        raise APIError(401, "Unauthorized", "Sensor API key is invalid")

    data = json_body()
    value = number_field(data, "value")
    timestamp = parse_datetime(data["timestamp"]) if "timestamp" in data else utcnow()
    if value < sensor.series.min_value or value > sensor.series.max_value:
        current_app.logger.warning("Rejected out-of-range measurement from sensor %s", sensor.id)
        field_error("value", "is outside the series range", 422)
    if timestamp > utcnow() + timedelta(minutes=5):
        current_app.logger.warning("Rejected future measurement from sensor %s", sensor.id)
        field_error("timestamp", "must not be more than 5 minutes in the future", 422)

    item = Measurement(series=sensor.series, sensor=sensor, value=value, timestamp=timestamp)
    sensor.last_measurement_at = timestamp
    db.session.add(item)
    db.session.commit()
    response = jsonify(measurement_json(item))
    response.status_code = 201
    response.headers["Location"] = f"/api/measurements/{item.id}"
    return response


@api.get("/measurements/<int:measurement_id>")
def get_measurement(measurement_id):
    item = find_by_id(Measurement, measurement_id)
    if not item:
        raise APIError(404, "Not Found", "Measurement does not exist")
    return jsonify(measurement_json(item))
