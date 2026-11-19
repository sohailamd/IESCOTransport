from django.db import migrations

class Migration(migrations.Migration):
    dependencies=[("fleet","0001_initial")]
    operations=[migrations.RunSQL(
        [
            "CREATE TRIGGER fleet_audit_no_update BEFORE UPDATE ON fleet_audit BEGIN SELECT RAISE(ABORT, 'Audit records are append-only'); END;",
            "CREATE TRIGGER fleet_audit_no_delete BEFORE DELETE ON fleet_audit BEGIN SELECT RAISE(ABORT, 'Audit records are append-only'); END;",
        ],
        ["DROP TRIGGER fleet_audit_no_update;","DROP TRIGGER fleet_audit_no_delete;"],
    )]
