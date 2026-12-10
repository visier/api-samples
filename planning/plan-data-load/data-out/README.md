# Planning Data Out

These examples use `PlanDataLoadApi.plan_data_download_without_preload_content` to download CSV or JSON Lines, and the same API collection's upload operation to validate and optionally upload CSV data. They use the monolithic `visier-platform-sdk` package. From this directory:

```bash
pip install -r requirements.txt
```

Configuration is loaded from the shared `.env` file in the parent directory. Authentication variables follow the [Python SDK configuration](https://github.com/visier/python-sdk). The helper also accepts the existing `VISIER_API` name as an alias for `VISIER_APIKEY`.

## Upload settings

Set the shared upload defaults in the parent `.env` file. Data In and Data Out use the same keys:

```env
METHOD=SKIP_ERRORS
CALCULATION=NONE
```

`METHOD` accepts `STRICT_UPLOAD` or `SKIP_ERRORS`. `STRICT_UPLOAD` writes only when every row passes validation; `SKIP_ERRORS` writes valid rows and skips rows with errors. Every write first runs `VALIDATE`, and the script uploads only when `--apply` is supplied. `CALCULATION` accepts `NONE`, `ROLLUP`, or `DISTRIBUTE`. Data Out scripts that upload accept `--method` and `--calculation`; command-line values override the shared `.env` defaults for that run.

## Download settings

Data Out downloads accept these optional shared `.env` settings, all of which also have same-named CLI options (with hyphens). CLI values override `.env`. Periods use `YYYY-MM-DD`; use dates present in the plan schema. Empty period, currency, and target-tenant values are omitted. Formula sanitization defaults to enabled and has no effect on JSON Lines output.

```env
PERIOD_START=
PERIOD_END=
CURRENCY=
SANITIZE_FORMULAS=true
TARGET_TENANT_ID=
```

For example, add `--period-start 2025-01-01 --period-end 2025-12-31 --currency USD --no-sanitize-formulas --target-tenant-id TENANT` to a download command. In round-trip workflows the selected currency and target tenant are passed to both source/target downloads and the upload. Period limits and formula sanitization apply to downloads only.

## Plan item selection

Set `PLAN_ITEMS` to comma-separated plan item IDs, or pass `--plan-items` to a script. Each Data Out script now calls plan details with `withSchema=true` to verify the selected items and discover segment levels. When no item override is supplied, it uses all plan item IDs listed in that plan's schema. The schema response exposes IDs, display names, and data types, but the sample does not infer whether each item is an editable assumption or a calculated projection. Specify an explicit selection when you want to limit the downloaded or updated items.

## Downloads

Download CSV:

```bash
python download_plan_data.py --format csv --output out/plan.csv
```

Download JSON Lines:

```bash
python download_plan_data.py --format jsonlines --output out/plan.jsonl
```

The plan tree downloader lists the main plan and descendants, then writes one CSV per plan:

```bash
python download_plan_tree.py --format csv --output-dir out/tree
```

## Round trips

The round-trip examples now live in [the `round-trip` folder](../round-trip/README.md). They share Data Out download settings and upload settings, reconcile source and target schemas, and keep `--apply` as the explicit write guard.

## Reset and whole-tree workflows

`reset_plan_data_to_zero.py` downloads the selected plan items, changes their values to zero, validates, and uploads only with `--apply`. Use `--tree` to walk the main plan and its subplans; the script applies the same status-based upload rules as the tree round-trip example and compares before/after values for each accessible plan. The calculation mode comes from `CALCULATION` or `--calculation`: `NONE` changes submitted cells without rolling values up or distributing them, `ROLLUP` propagates loaded values to parent and ancestor rows, and `DISTRIBUTE` propagates parent values to children. Check the target plan hierarchy before choosing either propagation mode.

The tree round-trip behavior is documented in [the `round-trip` folder](../round-trip/README.md). Subplan status is treated as a candidate editability signal; server-side `VALIDATE` remains authoritative.

## Operational findings

The live run notes, including the `RCIP980003` download failure, schema-driven segment mapping, validation outcomes, and remaining mapping limits, are in [DATA_OUT_RUN_REPORT.md](DATA_OUT_RUN_REPORT.md).
