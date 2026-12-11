# Planning Data Load samples

This sample area has separate examples for [Data In](data-in), [Data Out](data-out), and [round trips](round-trip). They read the shared `.env` file at this directory root. Install the requirements in the relevant sample folder.

Copy [`.env.example`](.env.example) to `.env` and fill in your tenant credentials, plan IDs, and source file paths.

The shared `.env` contains the common upload settings `METHOD` and `CALCULATION`. Both Data In and Data Out use them, and each supports `--method` and `--calculation` overrides for one run. CLI values take precedence over `.env`; defaults are `METHOD=SKIP_ERRORS` and `CALCULATION=NONE`.

Data Out download parameters use `PERIOD_START`, `PERIOD_END`, `CURRENCY`, `SANITIZE_FORMULAS`, and `TARGET_TENANT_ID`, because these settings do not apply to Data In or uploads. Every Data Out write runs `VALIDATE` first and requires `--apply` before it uploads.
