from datetime import datetime, timezone

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Admin(db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False, unique=True)
    password_hash = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class AccessToken(db.Model):
    __tablename__ = "access_tokens"

    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admins.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)

    admin = db.relationship("Admin", backref=db.backref("tokens", cascade="all, delete-orphan"))


class Series(db.Model):
    __tablename__ = "series"
    __table_args__ = (
        db.CheckConstraint("min_value < max_value", name="valid_value_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    min_value = db.Column(db.Float, nullable=False)
    max_value = db.Column(db.Float, nullable=False)
    color = db.Column(db.String(7), nullable=False)
    icon = db.Column(db.String(30))
    unit = db.Column(db.String(20))

    sensors = db.relationship(
        "Sensor",
        back_populates="series",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    measurements = db.relationship(
        "Measurement",
        back_populates="series",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Sensor(db.Model):
    __tablename__ = "sensors"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    series_id = db.Column(
        db.Integer,
        db.ForeignKey("series.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    api_key_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_measurement_at = db.Column(db.DateTime)

    series = db.relationship("Series", back_populates="sensors")
    measurements = db.relationship("Measurement", back_populates="sensor", passive_deletes=True)


class Measurement(db.Model):
    __tablename__ = "measurements"
    __table_args__ = (
        db.Index("ix_measurements_series_timestamp", "series_id", "timestamp"),
    )

    id = db.Column(db.Integer, primary_key=True)
    series_id = db.Column(
        db.Integer,
        db.ForeignKey("series.id", ondelete="CASCADE"),
        nullable=False,
    )
    sensor_id = db.Column(
        db.Integer,
        db.ForeignKey("sensors.id", ondelete="SET NULL"),
        nullable=True,
    )
    value = db.Column(db.Float, nullable=False)
    timestamp = db.Column(db.DateTime, nullable=False)

    series = db.relationship("Series", back_populates="measurements")
    sensor = db.relationship("Sensor", back_populates="measurements")
