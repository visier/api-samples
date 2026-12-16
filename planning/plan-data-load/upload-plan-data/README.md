# Upload Plan Data

This sample reads data from a source file and uploads it to a specific plan and scenario using the [Plan Data Load API](https://docs.visier.com/visier-people/Default.htm#cshid=1053). The included example uses `source.csv`.

## Getting Started

### Environment

From the repository root, install Python 3.10 or newer and this sample's dependencies:

```bash
python -m pip install -r planning/plan-data-load/upload-plan-data/requirements.txt
```

This sample also uses `plan_data_load_common.py` and `.env.example` from the parent `planning/plan-data-load` folder. Download that folder or clone the repository, and run the commands from the repository root.

Run the sample from the repository root:

```bash
python -m planning.plan-data-load.upload-plan-data.main
```

### Configuration

The sample reads the shared `.env` file in the parent directory. Copy [the example `.env` file](../.env.example) to `../.env` and fill in `VISIER_APIKEY`, the other authentication details, plan IDs, and source file paths. The user must own the plan or have co-owner access. For more information about access requirements, see [Plan Data Load API](https://docs.visier.com/visier-people/Default.htm#cshid=1053).

Set the plan and scenario to update:

```env
PLAN_ID=plan-id
SCENARIO_ID=scenario-id
```

Override either value for one run with `--plan-id` or `--scenario-id`:

```bash
python -m planning.plan-data-load.upload-plan-data.main --plan-id PLAN_UUID --scenario-id SCENARIO_UUID
```

Set the source file and generated file paths:

```env
SOURCE_FILENAME=source.csv
MAPPED_DATA_LOAD_FILENAME=mapped-data-load.csv
MAPPED_ADD_REMOVE_FILENAME=mapped-add-remove.csv
```

Set the upload method and calculation mode:

```env
METHOD=SKIP_ERRORS
CALCULATION=NONE
```

`METHOD` determines how the API handles row validation errors:

- `VALIDATE`: Checks the data without writing plan rows or values.
- `SKIP_ERRORS`: Uploads valid rows and skips rows with errors.
- `STRICT_UPLOAD`: Uploads only when every row passes validation.

The sample first sends a `VALIDATE` request. It then uses the configured `METHOD` for row additions and the final data upload. This preserves `METHOD=VALIDATE` for existing `.env` files. You can also override settings for one run:

```bash
python -m planning.plan-data-load.upload-plan-data.main --method STRICT_UPLOAD --calculation NONE
```

The `CALCULATION` setting controls how uploaded values affect parent and child rows:

- `NONE`: Applies loaded values without rolling them up or distributing them. This is the default.
- `ROLLUP`: Rolls loaded values up to parent and ancestor rows.
- `DISTRIBUTE`: Distributes loaded parent values to child rows.

## Usage

The sample maps source data to the plan schema, validates the mapped file, adds any missing plan rows, and uploads the plan values. It handles missing rows. Update the mapping functions to handle other source-specific errors.

With `METHOD=SKIP_ERRORS`, valid rows can be uploaded even when other rows fail. The sample reports each row error with its row number, error code, and message, then exits with a nonzero status if row addition or the final data upload reports errors. Rows already added or uploaded are not rolled back.

Before using a different source file, update these functions in `main.py`:

- `get_source_data`: Reads the included `source.csv`. Change it to retrieve data from your source system.
- `map_data`: Maps the source data to the plan schema. Update `map_row_data` and `generate_time_lookup` to match your source file.
