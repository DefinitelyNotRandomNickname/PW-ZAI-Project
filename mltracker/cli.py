import click
from flask import current_app

from .extensions import db, password_hasher
from .models import Admin, Measurement, Sensor, Series


def register_commands(app):
    @app.cli.command("create-admin")
    @click.option("--username", help="Administrator username")
    @click.option("--password", help="Administrator password")
    def create_admin(username, password):
        username = username or current_app.config["ADMIN_USERNAME"]
        password = password or current_app.config["ADMIN_PASSWORD"]
        if not password:
            password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        if len(password) < 8:
            raise click.ClickException("Password must contain at least 8 characters")
        if Admin.query.filter_by(username=username).first():
            raise click.ClickException(f"Administrator {username!r} already exists")

        db.session.add(Admin(username=username, password_hash=password_hasher.hash(password)))
        db.session.commit()
        click.echo(f"Created administrator {username!r}")

    @app.cli.command("clear-series")
    @click.option("--yes", is_flag=True, help="Skip the confirmation prompt")
    def clear_series(yes):
        series_count = Series.query.count()
        sensor_count = Sensor.query.count()
        measurement_count = Measurement.query.count()

        if not series_count:
            click.echo("No series to delete")
            return
        if not yes:
            click.confirm(
                "Delete all training data "
                f"(series={series_count}, sensors={sensor_count}, "
                f"measurements={measurement_count})?",
                abort=True,
            )

        for item in Series.query.all():
            db.session.delete(item)
        db.session.commit()
        click.echo(
            "Deleted training data: "
            f"series={series_count}, sensors={sensor_count}, "
            f"measurements={measurement_count}"
        )
