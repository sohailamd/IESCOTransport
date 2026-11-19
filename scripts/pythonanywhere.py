"""Initialize a fresh PythonAnywhere test instance and load its private configuration."""
import argparse
import json
import os
import re
import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet

PROJECT = Path(__file__).resolve().parent.parent
PRIVATE_DIR = Path.home() / ".iesco-transport-test"
KEY_FILE = PRIVATE_DIR / "runtime.json"


def configure():
    config = json.loads(KEY_FILE.read_text(encoding="utf-8"))
    os.environ.update({
        "DJANGO_SETTINGS_MODULE": "tms.settings",
        "TMS_HOST": config["host"],
        "TMS_HTTPS": "1",
        "TMS_DATA_DIR": str(PRIVATE_DIR / "data"),
        "TMS_SECRET_KEY": config["secret_key"],
        "TMS_DATA_KEY": config["data_key"],
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Your web app hostname, without https://")
    host = parser.parse_args().host.strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+\.(?:eu\.)?pythonanywhere\.com", host):
        parser.error("Enter the hostname shown in the PythonAnywhere Web tab.")
    PRIVATE_DIR.mkdir(mode=0o700, exist_ok=True)
    if KEY_FILE.exists():
        existing = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        if existing["host"] != host:
            parser.error("Existing test configuration belongs to a different hostname.")
    else:
        if (PRIVATE_DIR / "data" / "fleet.sqlite3").exists():
            parser.error("The database already exists. Restore its original runtime.json.")
        with os.fdopen(os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump({"host": host, "secret_key": secrets.token_urlsafe(64),
                       "data_key": Fernet.generate_key().decode("ascii")}, stream)
    configure()
    sys.path.insert(0, str(PROJECT))
    import django
    from django.core.management import call_command

    django.setup()
    call_command("migrate", interactive=False)
    call_command("ensure_operator")


if __name__ == "__main__":
    main()
