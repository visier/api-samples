# Download Plan Data

These examples use the [Planning Data Load API](https://docs.visier.com/developer/apis/planning/planning-data-load/planning-data-load-api.htm) to download plan data as CSV or JSON Lines. They can also validate and upload CSV files. They use the shared `.env` file in the parent directory.

## Getting Started

### Environment

From the repository root, install Python 3.10 or newer and this sample's dependencies:

```bash
python -m pip install -r planning/plan-data-load/download-plan-data/requirements.txt
```

### Configuration

Copy [the example `.env` file](../.env.example) to `../.env` and fill in `VISIER_APIKEY`, the other authentication details, and plan IDs. The samples use the Visier Platform Python SDK. The user must own the plan or have co-owner access. See the [Plan Data Load API access requirements](https://docs.visier.com/developer/apis/planning/planning-data-load/planning-data-load-api.htm).

Set the plan and scenario to use:

```env
PLAN_ID=plan-id
SCENARIO_ID=scenario-id
```

To download plan data, pass `--plan-id` and `--scenario-id` to override the `.env` values. To download data for a main plan and its subplans, pass both IDs. The exact scenario UUID must be available on each plan; plans without it are reported as failures.

### Plan item selection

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
SANITIZE_FORMULAS=true
TARGET_TENANT_ID=
```

`PERIOD_START` and `PERIOD_END` use `YYYY-MM-DD` dates listed in the plan schema. If you don't specify `CURRENCY` or `TARGET_TENANT_ID`, the script omits them. Formula sanitization is enabled by default, accepts only `true` or `false`, and does not affect JSON Lines downloads.

You can override these settings with command-line options. For example:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_data --period-start 2025-01-01 --period-end 2025-12-31 --currency USD --no-sanitize-formulas
```

The options are `--period-start`, `--period-end`, `--currency`, `--sanitize-formulas`, `--no-sanitize-formulas`, and `--target-tenant-id`. Command-line values take precedence over `.env`. Round trips pass the selected currency and target tenant to both downloads and uploads; period and formula settings apply only to downloads.

### Upload settings

Scripts that upload data use the shared `METHOD` and `CALCULATION` settings:

```env
METHOD=SKIP_ERRORS
CALCULATION=NONE
```

For uploads, `METHOD` accepts `STRICT_UPLOAD` or `SKIP_ERRORS`. Each write first validates the file. The script uploads only when you supply `--apply`. You can override the settings for one run with `--method` and `--calculation`. `CALCULATION` accepts `NONE`, `ROLLUP`, or `DISTRIBUTE`.

## Usage

### Download plan data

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

### Download plan data for a main plan and its subplans

This example lists the main plan and its subplans, then downloads one CSV for each accessible plan:

```bash
python -m planning.plan-data-load.download-plan-data.download_plan_and_subplans --plan-id MAIN_PLAN_UUID --scenario-id SCENARIO_UUID --format csv --output-dir out/plan-and-subplans
```

### Reset plan data to zero

Reset downloads the selected plan items and writes `0` into every selected item cell in every downloaded row. It validates the zero file and uploads only with `--apply`. When including subplans, the script processes plans whose workflow state allows data updates and reports plans it skips. It does not submit, consolidate, or reopen subplans. If a main plan has an open collaboration, some parent values may stay locked until the subplanner completes the normal subplan workflow.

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

With `--apply`, the script downloads each uploaded plan again and compares values by period and segment row. Exit status `0` means the reset completed. If an upload fails, values remain nonzero, or a skipped plan has nonzero values, the script continues processing the other plans, lists the affected plans, and exits nonzero. A nonzero exit does not undo plans that were already reset. Without `--apply`, the script only validates the zero files and does not reset data.

`CALCULATION` controls how uploaded values affect parent and child rows. `NONE` does not roll up or distribute values. `ROLLUP` propagates values to parents and ancestors. `DISTRIBUTE` propagates parent values to children. Check the plan structure before choosing a propagation mode.

### Transfer plan data between plans

For round trips between a source and target plan, see the [Plan Data Round Trip examples](../download-upload-round-trip/README.md).
