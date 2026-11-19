# Project review — 19 November 2026

## Completed in this review

- Fixed policy saves returning to the wrong Settings page.
- Added deletion for token tax rates, with confirmation and audit records.
- Corrected the Dropdown options page title.
- Added a Depreciation valuation worksheet to the complete Departments Excel export, including missing-input explanations.
- Updated checks to match separate Settings pages and the inspection-based odometer workflow.
- Added a depreciation calculation regression check for next-year commencement and the salvage floor.
- Fixed office/status choice initialization on an empty database, which blocked fresh setup and backup verification.

## Verification

- Application suite: all 33 tests passed after the final fixes.
- Backup drill: encrypted archive created, verified, and restored with database records and private files in a temporary environment.
- No pending schema changes detected.

## Remaining scope requiring further work or business inputs

- Token tax assessment calculations: rate records exist, but the specification includes jurisdiction, due-date and late-fee rules that need approved calculation examples.
- Depreciation policy transitions: the current valuation applies one selected policy from the configured commencement date. Effective-dated changes and accounting-period posting need defined accounting rules.
- Vehicles missing purchase cost/date or category policies cannot produce reliable valuations; values must be supplied rather than inferred.
- Browser-based regression coverage for the custom dropdowns, responsive layouts, printing and download progress.
- Performance qualification against the README targets of 10,000 vehicles and 50,000 report rows.
- Expanded imports for linked histories and media, beyond the existing office/vehicle importer.
- Backup scheduling and a restore drill against the actual operational backup destination.

These are not represented as implemented or production-qualified by this review.
