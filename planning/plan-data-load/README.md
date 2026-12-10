# Planning Data Load

These samples use the Planning Data Load API to upload plan data, download plan data, and transfer data between plans.

## Getting Started

Copy [`.env.example`](.env.example) to `.env` and fill in your tenant credentials, plan IDs, and source file paths. The examples share this `.env` file. Install dependencies from the relevant sample directory using its `requirements.txt` file.

## Configuration

The shared `.env` file contains the upload settings `METHOD` and `CALCULATION`. The default values are `METHOD=SKIP_ERRORS` and `CALCULATION=NONE`. Upload Plan Data, Download Plan Data, and Plan Data Round Trip examples accept `--method` and `--calculation` command-line options. Command-line values take precedence over `.env`.

Upload Plan Data and Download Plan Data accept `--plan-id` and `--scenario-id`. For a main plan and its subplans, provide a scenario UUID that exists on each plan; the samples stop and report a plan-specific failure when it does not. Round trips use `SOURCE_PLAN_ID`, `SOURCE_SCENARIO_ID`, `TARGET_PLAN_ID`, and `TARGET_SCENARIO_ID`, with matching source and target command-line options. Command-line values take precedence over `.env`.

Upload Plan Data accepts these methods:

- `VALIDATE`: Checks the data without writing plan rows or values. The Upload Plan Data sample supports this method for existing `.env` files.
- `SKIP_ERRORS`: Uploads valid rows and skips rows with errors.
- `STRICT_UPLOAD`: Uploads only when every row passes validation.

Download Plan Data and Plan Data Round Trip use `STRICT_UPLOAD` or `SKIP_ERRORS` when uploading. They validate each file before upload and write data only when you supply `--apply`.

The calculation setting controls whether values roll up, distribute, or stay unchanged. Use `NONE`, `ROLLUP`, or `DISTRIBUTE`. See each sample README for details.

## Upload Plan Data

The [Upload Plan Data sample](upload-plan-data/README.md) maps a source CSV to a plan schema, adds missing rows when needed, and uploads plan values.

## Download Plan Data

The [Download Plan Data samples](download-plan-data/README.md) download CSV or JSON Lines files, download data for a main plan and its subplans, and reset every selected plan item value in each downloaded row to zero.

## Transfer Plan Data Between Plans

The [Plan Data Round Trip samples](download-upload-round-trip/README.md) download data from a source plan, map it to a target plan, validate it, and optionally upload it.
