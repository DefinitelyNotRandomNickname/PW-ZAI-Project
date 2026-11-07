import click
from flask import current_app

from .extensions import db, password_hasher
from .models import Admin


def register_commands(app):
    @app.cli.command("create-admin")
    @click.option("--username", help="Login administratora")
    @click.option("--password", help="Hasło administratora")
    def create_admin(username, password):
        username = username or current_app.config["ADMIN_USERNAME"]
        password = password or current_app.config["ADMIN_PASSWORD"]
        if not password:
            password = click.prompt("Hasło", hide_input=True, confirmation_prompt=True)
        if len(password) < 8:
            raise click.ClickException("Hasło musi mieć co najmniej 8 znaków")
        if Admin.query.filter_by(username=username).first():
            raise click.ClickException(f"Administrator {username!r} już istnieje")

        db.session.add(Admin(username=username, password_hash=password_hasher.hash(password)))
        db.session.commit()
        click.echo(f"Utworzono administratora {username!r}")
