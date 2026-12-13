from hashlib import sha256
from os import environ
from pathlib import Path

from src.erp import create_app

port = int(environ.get("ERP_PORT", "5000"))
identity = f"{Path(__file__).resolve()}:{port}"
config = {"SESSION_COOKIE_NAME": "erp_" + sha256(identity.encode()).hexdigest()[:20]}
if database := environ.get("ERP_DATABASE_URI"):
    config["SQLALCHEMY_DATABASE_URI"] = database
app = create_app(config)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=port)
