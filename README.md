# IESCO Transport Management System

Local fleet management for one administrator. This build implements the core Phase 1 workflows from the supplied specification.

## Run on Windows

1. Install CPython 3.12 on the Windows PC. From PowerShell in this project folder, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

2. On the first run, enter your administrator username and choose a password when prompted. Use at least 12 characters with uppercase, lowercase, digits and symbols. Keep the username out of the password.
3. Open [IESCO Transport](http://127.0.0.1:8001/), sign in, and enroll an authenticator. On subsequent sign-ins, include its six-digit code. To use a different port, pass `-Port 8002` to the startup script. Stop the server with Ctrl+C in its terminal.

If the server is already running and you still need to create the administrator, run `powershell -ExecutionPolicy Bypass -File .\start.ps1 -SetupOnly`.

The startup script installs dependencies on first run if needed. Waitress serves only on the loopback address. SQLite, protected media and generated key configuration are under `data/`. Use a designated Windows account and restrict the directory to that account. Keep a separate secure copy of `data/runtime-keys.json`, use an encrypted Windows drive and encrypted backup destination, and keep the workstation updated.

## Administrator and operator guide

- **Settings** holds the financial-year start month and report year label, plate pattern, plate separator, plate casing, category depreciation policies, effective-dated tax rates and security options. The financial year starts on 1 July by default. Registration starts in free-text mode with uppercase display and normalized duplicate blocking. Category policies and tax rates start empty. Approved rates and depreciation parameters are maintained by the administrator. The calculation engines belong to Phase 2.
- **Offices** supports parent offices, unlimited hierarchy depth, expandable branches and deactivation. Create at least one active office before registering vehicles.
- **Vehicle register** supports new and existing vehicles, search and office/status filtering. Open a vehicle dossier to record status history, assign a person, upload a JPEG/PNG photo or PDF, request a movement, or set a reminder. Archived vehicles leave the active register and retain their stored history.
- **Transfers** begin as requests. Dispatch from the vehicle dossier, then confirm receipt or cancel. Dispatch puts the vehicle in transit and blocks new assignments. Receipt updates the office and closes the prior assignment.
- **Reminders** displays manual reminders, document expiries and warranty expiries. Open a manual reminder to complete it and optionally record a note.
- **Import data** provides the Excel template. Import Offices before Vehicles. Preserve sheet headers and use dates like 16/Nov/2026 or Excel dates (ISO dates are also accepted). Validate the batch, review the row-numbered errors, and submit the file again to save it. Commit is transactional and validates again. Upload media from vehicle dossiers.
- **Reports** provides the vehicle register and fleet status, with office subtree and status filters plus search. Export as PDF, Excel or CSV. Each generated result has a reference, operator, date, time and filters. The on-screen preview shows up to 100 records. Use exports for the full filtered dataset.
- **Audit trail** records administrative activity and data edits. The database blocks updates and deletes to audit rows.
- **Account recovery** is a local operating-system administrator procedure. With the app environment loaded, run `manage.py unlock_operator USERNAME` using the project virtual environment to clear a lockout. Preserve access to the registered authenticator.

## Backup and restore

Use **Backup** to download an encrypted archive or use the PowerShell wrapper for scheduled copies:

```powershell
.\backup.ps1 -Action create -Path 'E:\IESCO-Backups'
.\backup.ps1 -Action verify -Path 'E:\IESCO-Backups\daily-YYYY-MM-DD.tms'
.\backup.ps1 -Action restore -Path 'E:\IESCO-Backups\daily-YYYY-MM-DD.tms' -Destination '.\restored-data'
```

Configure Windows Task Scheduler under the application's Windows account to run the create command daily at 02:00 PKT. The command retains 30 daily and 12 monthly archive slots. Back up the key file separately. Restoration verifies SQLite integrity and extracts database and files into an empty destination. With the app stopped, preserve the current `data/` directory, then place the verified restored database and media into a replacement `data/` directory along with the original `runtime-keys.json`. Start the app and check sign-in, fleet counts, a private attachment and a report. Run a restore drill monthly and record the actual recovery time.

## Architecture

```mermaid
flowchart LR
    A[Browser on the Windows PC] --> B[Waitress on loopback]
    B --> C[Django authentication and access gate]
    C --> D[Fleet views and form validation]
    D --> E[(SQLite and append-only audit)]
    D --> F[Private attachment storage]
    E --> G[Encrypted backup archive]
    F --> G
```

Django renders the interface with locally served CSS and JavaScript. Django migrations in `fleet/migrations/` define the schema. Offices use a self-referencing hierarchy. Vehicles reference their current office. Status events, assignments, transfers, attachments and reminders reference vehicles. The business tables use UUIDs and timestamps, and the audit log uses an integer sequence. Vehicle registration is indexed by its normalized unique key. The single-admin access policy covers all fleet records.

For a later PostgreSQL migration, stage a copy, replace the SQLite-specific audit triggers with PostgreSQL triggers, apply the schema, copy the records and sequence state, carry private media and keys separately, and repeat the access and restore checks before cutover.

## Verification and sign-off

Run these commands from PowerShell:

```powershell
$env:TMS_SECRET_KEY = 'local-test-only-key'
.\.venv\Scripts\python.exe manage.py test fleet --noinput
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe scripts\verify_backup.py
```

The suite covers the login gate for private routes, non-admin denial, missing record identifiers, CSRF, replay-protected TOTP and lockout, settings and plate validation, history and assignment/transfer transitions, encrypted personal fields, image validation and private file delivery, audited report export, append-only auditing and transactional import. The separate backup verification restores both SQLite data and a private attachment from an encrypted archive.

Before operational sign-off, enroll the designated administrator, configure policy values, validate representative fleet imports, review printed reports, and run the restore drill with the actual backup drive. Performance targets at 10,000 vehicles and 50,000 report rows, antivirus integration and browser-by-browser qualification require workstation verification. The local charts and autocomplete use standard HTML and JavaScript. The first-pass importer handles office and vehicle datasets; linked folder media and Phase 2 dataset imports are outside this build. The audit retention setting records policy while the database retains existing entries.

