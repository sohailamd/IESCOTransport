import sqlite3
import zipfile
import io
from pathlib import Path, PurePosixPath
from contextlib import closing
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from cryptography.fernet import InvalidToken
from fleet.data_tools import backup_bytes
from fleet.models import Audit
from fleet.security import crypt

class Command(BaseCommand):
    help="Create rotating backups, validate an archive, or restore into a new directory."

    def add_arguments(self,parser):
        parser.add_argument("action",choices=["create","verify","restore"])
        parser.add_argument("path",type=Path)
        parser.add_argument("--destination",type=Path)

    def handle(self,*args,**options):
        action,path=options["action"],options["path"]
        if action=="create":
            path.mkdir(parents=True,exist_ok=True)
            today=timezone.localdate()
            Audit.objects.create(user="System",action="Create encrypted backup",request_path="fleet_backup")
            content=backup_bytes()
            self.write(path/f"daily-{today.isoformat()}.tms",content)
            monthly=path/f"monthly-{today:%Y-%m}.tms"
            if not monthly.exists():
                self.write(monthly,content)
            for file in sorted(path.glob("daily-????-??-??.tms"),reverse=True)[30:]+sorted(path.glob("monthly-????-??.tms"),reverse=True)[12:]:
                file.unlink()
            self.stdout.write("Encrypted backup created.")
            return
        destination=options["destination"]
        if action=="restore" and (not destination or destination.exists()):
            raise CommandError("Provide a new, unused --destination directory.")
        import tempfile
        try:
            with tempfile.TemporaryDirectory() as temp:
                stage=Path(temp)
                with zipfile.ZipFile(io.BytesIO(crypt().decrypt(path.read_bytes()))) as archive:
                    names=archive.namelist()
                    if len(names)!=len(set(names)) or "fleet.sqlite3" not in names:
                        raise CommandError("Archive contents are invalid.")
                    for name in names:
                        p=PurePosixPath(name)
                        if "\\" in name or ":" in name or p.is_absolute() or ".." in p.parts or (name!="fleet.sqlite3" and (len(p.parts)<2 or p.parts[0]!="media")):
                            raise CommandError("Archive contains an invalid path.")
                        target=stage.joinpath(*p.parts)
                        target.parent.mkdir(parents=True,exist_ok=True)
                        target.write_bytes(archive.read(name))
                with closing(sqlite3.connect(stage/"fleet.sqlite3")) as database:
                    if database.execute("PRAGMA integrity_check").fetchone()!=("ok",):
                        raise CommandError("Database integrity verification failed.")
                if action=="restore":
                    import shutil
                    destination.mkdir(parents=True)
                    shutil.copytree(stage,destination,dirs_exist_ok=True)
        except (InvalidToken,zipfile.BadZipFile,sqlite3.DatabaseError,OSError) as error:
            raise CommandError("Cannot validate the archive with the configured encryption key.") from error
        self.stdout.write("Archive verified." if action=="verify" else "Verified database and media restored to the destination.")

    @staticmethod
    def write(path,data):
        staging=path.with_suffix(".tmp")
        staging.write_bytes(data)
        staging.replace(path)

