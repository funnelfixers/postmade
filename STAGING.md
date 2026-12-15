# Postmade staging

The staging branch runs with its own Railway service, password, SQLite file and media volume. Keep POSTMADE_STAGE=1 on staging only. The first boot seeds the brand profile from BRAND_JSON. Editing the environment variable later leaves existing profile data in SQLite intact. Edit the profile in Merk.

## Checks

Run `python -m unittest discover -s tests` from the repository root with FFmpeg and ffprobe installed. The tests use temporary storage. In the deployed staging container, `python -m app.stage_check` runs an isolated synthetic export check with a 24 fps input going through the library normalizer. It never writes to the live library. Set CHECK_TRANSCRIPTION=1 only for an additional billed speech check using a synthetic English sentence. No publishing is involved.

For phone acceptance, open staging in Safari, record a Dutch idea, disconnect before stopping, then reload after reconnecting. Confirm the local recording plays and can be transcribed once. Check that the idea and reference survive refresh until submitted. Inspect edits and both exports on a real clip. Test a carousel with a photo and a reel with a short moving clip. Confirm the active account and destination before sharing.

## Recovery

Daily database copies live in /data/snapshots on the same volume. Seven dates are retained. Before restoring, stop writes and preserve the current database, any WAL files and the media tree. Check the selected copy in isolation with SQLite PRAGMA quick_check, then verify item and library records against the files. A separate copy of the complete volume is needed for loss of the service volume.

Old render pruning is disabled by default. Setting RENDER_RETENTION_DAYS to a positive integer enables pruning after successful jobs. Only version directories older than the cutoff and below the previous version are eligible.

## Usage

The per-item display estimates model spend using public standard rates on 2026-12-15. MODEL_USD_RATES accepts a JSON map keyed by model, with input_tokens and output_tokens in USD per million, and minutes in USD per minute. Unpriced models or fields cause the estimate to be withheld. The counter covers successful calls on the item worker, including revisions. It excludes separate voice capture, asynchronous reference and library processing, external data collection, storage and hosting. It is not a billing report.
