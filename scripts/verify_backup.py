"""Exercise the offline backup and restore commands using disposable data."""
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from contextlib import closing
from cryptography.fernet import Fernet

project=Path(__file__).resolve().parent.parent
(project/"data").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=project/"data") as directory:
    root=Path(directory)
    source=root/"source"
    env={**os.environ,"TMS_SECRET_KEY":"temporary-backup-test","TMS_DATA_KEY":Fernet.generate_key().decode(),"TMS_DATA_DIR":str(source)}
    def manage(*args):
        subprocess.run([sys.executable,"manage.py",*args],cwd=project,env=env,check=True)
    manage("migrate","--noinput","--verbosity","0")
    manage("shell","-c","from fleet.models import Office; Office.objects.create(code='TEST',name='Test office',office_type='Other')")
    media=source/"media"/"fleet"
    media.mkdir(parents=True)
    (media/"sample.pdf").write_bytes(b"sample attachment")
    copies=root/"copies"
    manage("fleet_backup","create",str(copies))
    archive=next(copies.glob("daily-*.tms"))
    assert len(list(copies.glob("monthly-*.tms")))==1
    assert archive.read_bytes().startswith(b"gA")
    manage("fleet_backup","verify",str(archive))
    restored=root/"restored"
    manage("fleet_backup","restore",str(archive),"--destination",str(restored))
    with closing(sqlite3.connect(restored/"fleet.sqlite3")) as db:
        assert db.execute("SELECT name FROM fleet_office").fetchone()==("Test office",)
    assert (restored/"media"/"fleet"/"sample.pdf").read_bytes()==b"sample attachment"
    print("Backup round trip verified for database records and private files.")

