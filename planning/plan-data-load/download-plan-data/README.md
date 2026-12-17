# Download Plan Data

These examples use the [Plan Data Load API](https://docs.visier.com/visier-people/Default.htm#cshid=1053) to download plan data as CSV or JSON Lines. They can also validate and upload CSV files. They use the shared `.env` file in the parent directory.

## Getting Started

### Environment

From the repository root, install Python 3.10 or newer and this sample's dependencies:

```bash
python -m pip install -r planning/plan-data-load/download-plan-data/requirements.txt
```

This sample also uses `plan_data_load_common.py` and `.env.example` from the parent `planning/plan-data-load` folder. Download that folder or clone the repository, and run the commands from the repository root.

### Configuration

Copy [the example `.env` file](../.env.example) to `../.env` and fill in `VISIER_APIKEY`, the other authentication details, and plan IDs. The samples use the Visier Platform Python SDK. The user must own the plan or have co-owner access. For more information about access requirements, see [Plan Data Load API](https://docs.visier.com/visier-people/Default.htm#cshid=1053).

Set the plan and scenario to use:

```env
PLAN_ID=plan-id
SCENARIO_ID=scenario-id
```

To download plan data, pass `--plan-id` and `--scenario-id` to override the `.env` values. To download data for a main plan and its subplans, pass both IDs. The exact scenario UUID must be available on each plan; plans without it are reported as failures.

### Plan Item Selection

Each download requires one or more plan item IDs. Set `PLAN_ITEMS` in `.env` or pass `--plan-items` on the command line. The API requires one or more `planItem` values; the scripts do not select all items automatically. Item IDs are checked against the plan schema, which also supplies the segment levels.

For example, in the Headcount and Cost Planning (New) model, `PLAN_ITEMS` can look like this:

```env
PLAN_ITEMS=Headcount_And_Cost_Planning.Headcount,Headcount_And_Cost_Planning.New_Hire_Annual_Employer_Insurance_And_Taxes
```

### Download Settings

These optional filters apply to plan data downloads:

```env
PERIOD_START=
PERIOD_END=
CURRENCY=
TARGET_TENANT_ID=
```

`PERIOD_START` and `PERIOD_END` use `YYYY-MM-DD` dates listed in the plan schema. If you don't specify `CURRENCY` or `TARGET_TENANT_ID`, the script omits them.

You can override these settings with command-line options. For example:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_data --period-start 2025-01-01 --period-end 2025-12-31 --currency USD
```

The options are `--period-start`, `--period-end`, `--currency`, and `--target-tenant-id`. Command-line values take precedence over `.env`. Round trips pass the selected currency and target tenant to both downloads and uploads; period settings apply only to downloads.

### Upload Settings

Scripts that upload data use the shared `METHOD` and `CALCULATION` settings:

```env
METHOD=SKIP_ERRORS
CALCULATION=NONE
```

For uploads, `METHOD` accepts `STRICT_UPLOAD` or `SKIP_ERRORS`. Each write first validates the file. The script uploads only when you supply `--apply`. You can override the settings for one run with `--method` and `--calculation`. `CALCULATION` accepts `NONE`, `ROLLUP`, or `DISTRIBUTE`.

## Usage

### Download Plan Data

Run these module commands from the repository root. The first example uses the plan items set in `.env`:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_data --format csv --output out/plan.csv
```

Choose a plan and scenario for one run:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_data --plan-id PLAN_UUID --scenario-id SCENARIO_UUID --output out/plan.csv
```

Pass the same `--plan-items` option when overriding the `.env` selection. Download a JSON Lines file using `PLAN_ITEMS`:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_data --format jsonlines --output out/plan.jsonl
```

### Download Plan Data for a Main Plan and Its Subplans

This example lists the main plan and its subplans, then downloads one CSV for each accessible plan:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_and_subplans --plan-id MAIN_PLAN_UUID --scenario-id SCENARIO_UUID --format csv --output-dir out/plan-and-subplans
```

### Reset Plan Data to Zero

For a writable plan, reset downloads the selected items, writes `0` into every selected cell, and validates the zero file. It uploads only with `--apply`. For a non-writable plan, it reports current nonzero values and skips creating and validating the zero file; with `--apply`, it exits nonzero if values remain. It does not submit, consolidate, or reopen subplans. If a main plan has an open collaboration, some parent values may stay locked until the subplanner completes the normal subplan workflow.

To reset one plan, pass `--plan-id` and `--scenario-id`. To include a main plan and its subplans, add `--include-subplans`; `--plan-id` selects the main plan, and the exact `--scenario-id` must be available on every plan.

Reset one plan:

```bash
python -m planning.plan-data-load.download-plan-data.reset_plan_data_to_zero --plan-id PLAN_UUID --scenario-id SCENARIO_UUID --apply
```

Reset the main plan and its subplans:

```bash
python -m planning.plan-data-load.download-plan-data.reset_plan_data_to_zero --include-subplans --plan-id MAIN_PLAN_UUID --scenario-id SCENARIO_UUID --apply
```

To reset every item in each plan schema, use `--all-plan-items` instead of `--plan-items`. This explicitly overrides `PLAN_ITEMS`:

```bash
python -m planning.plan-data-load.download-plan-data.reset_plan_data_to_zero --plan-id PLAN_UUID --scenario-id SCENARIO_UUID --all-plan-items --apply
```

The API can reject schema items that are not loadable. The script validates the reset file first and reports remaining values after an applied reset.

With `--apply`, the script downloads each uploaded plan again and compares values by period and segment row. Exit status `0` means the reset completed without row errors. If validation or upload reports row errors, values remain nonzero, or a skipped plan has nonzero values, the script continues processing the other plans, lists the affected plans, and exits nonzero. With `SKIP_ERRORS`, accepted rows may already have been reset; a nonzero exit does not undo them. Without `--apply`, the script only validates the zero files and does not reset data; validation row errors produce a nonzero exit.

`CALCULATION` controls how uploaded values affect parent and child rows. `NONE` does not roll up or distribute values. `ROLLUP` propagates values to parents and ancestors. `DISTRIBUTE` propagates parent values to children. Check the plan structure before choosing a propagation mode.

### Transfer Plan Data Between Plans

For round trips between a source and target plan, see the [Plan Data Round Trip examples](../download-upload-round-trip/README.md).
