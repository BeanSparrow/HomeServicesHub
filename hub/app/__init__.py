import logging

from flask import Flask, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .config import load_config


def create_app() -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = Flask(__name__)
    app.config.update(load_config())
    # Behind Caddy: trust one proxy hop for client IP, scheme, host and prefix.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    db.init_app(app)

    from .admin import bp as admin_bp
    from .api import bp as api_bp
    from .views import bp as views_bp

    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    @app.get("/kit/<path:filename>")
    def kit(filename):
        """Shared UI kit used by the hub and every module (via the proxy)."""
        return send_from_directory(app.config["KIT_DIR"], filename, max_age=300)

    @app.context_processor
    def inject_globals():
        return {"household": app.config["HOUSEHOLD_NAME"]}

    return app
