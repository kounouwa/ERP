from pathlib import Path
from secrets import token_hex

import click
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event

db = SQLAlchemy()


def create_app(config=None):
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.config.update(
        SECRET_KEY=token_hex(32),
        SQLALCHEMY_DATABASE_URI="sqlite:///erp-mvp.db",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    if config:
        app.config.update(config)
    db.init_app(app)

    from .web.routes import bp
    app.register_blueprint(bp)

    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    @app.cli.command("init-demo")
    def init_demo():
        from .seed import seed_demo
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        db.create_all()
        seed_demo()
        click.echo("Demo database initialized.")

    @app.cli.command("check-labor")
    @click.option("--hours", required=True)
    @click.option("--rate", required=True)
    def check_labor(hours, rate):
        from decimal import Decimal, DecimalException

        from .core.costing import labor_cost
        try:
            hours, rate = Decimal(hours), Decimal(rate)
            if not hours.is_finite() or not rate.is_finite() or hours < 0 or rate < 0:
                raise ValueError
            click.echo(labor_cost(hours, rate))
        except (DecimalException, ValueError):
            raise click.ClickException("Hours and rate must be finite non-negative numbers.") from None

    return app
