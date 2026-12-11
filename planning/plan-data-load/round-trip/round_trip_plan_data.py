"""Download plan data and validate or upload it to a target plan."""

import argparse
import csv
import os
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-out"))

from data_out_common import (
    add_download_arguments,
    CALCULATION_METHODS,
    UPLOAD_METHODS,
    create_apis,
    download_to_file,
    get_plan_schema,
    map_csv_to_schema,
    normalize_csv_label,
    require_env,
    require_shared_plan_items,
    response_summary,
    resolve_download_options,
    validate_and_upload,
)


def read_csv(path):
    with Path(path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        return reader.fieldnames or [], list(reader)


def write_single_cell_patch(source_path, target_path, destination, item_id, increment, item_ids):
    source_fields, source_rows = read_csv(source_path)
    target_fields, target_rows = read_csv(target_path)
    source_columns = {normalize_csv_label(name): name for name in source_fields}
    target_columns = {normalize_csv_label(name): name for name in target_fields}
    if item_id not in source_columns or item_id not in target_columns:
        raise SystemExit(f"Plan item {item_id!r} is not present in both plan exports")

    display_suffix = " (Display Name)"
    key_names = [
        normalize_csv_label(name)
        for name in target_fields
        if normalize_csv_label(name) != "periodId"
        and normalize_csv_label(name) not in item_ids
        and not normalize_csv_label(name).endswith(display_suffix)
    ]
    key_names.insert(0, "periodId")

    missing_keys = [name for name in key_names if name not in source_columns]
    if missing_keys:
        raise SystemExit("Source export is missing row key columns: " + ", ".join(missing_keys))

    target_rows_by_key = {}
    for row in target_rows:
        key = tuple(
            normalize_csv_label(row[target_columns[name]])
            for name in key_names
        )
        if key in target_rows_by_key:
            raise SystemExit("Target export has duplicate period/segment keys; patch is ambiguous")
        target_rows_by_key[key] = row

    selected = None
    for row_number, source_row in enumerate(source_rows, start=1):
        key = tuple(
            normalize_csv_label(source_row[source_columns[name]])
            for name in key_names
        )
        target_row = target_rows_by_key.get(key)
        if target_row is None:
            continue
        target_value = normalize_csv_label(
            target_row[target_columns[item_id]]
        ).strip().replace(",", "")
        if not target_value:
            continue
        try:
            target_decimal = Decimal(target_value)
        except (InvalidOperation, ValueError):
            continue
        selected = (row_number, target_row, target_decimal + increment)
        break

    if selected is None:
        raise SystemExit(
            "No source row has a matching target row with a non-empty numeric value; "
            "cannot apply the requested increment."
        )

    row_number, target_row, updated_value = selected
    patch_fields = [target_columns[name] for name in key_names]
    patch_fields.append(target_columns[item_id])
    row = {
        target_columns[name]: target_row[target_columns[name]]
        for name in key_names
    }
    row[target_columns[item_id]] = format(updated_value, "f")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=patch_fields)
        writer.writeheader()
        writer.writerow(row)
    return destination, row_number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-plan-id", help="Defaults to SOURCE_PLAN_ID or PLAN_ID")
    parser.add_argument("--source-scenario-id", help="Defaults to SOURCE_SCENARIO_ID or SCENARIO_ID")
    parser.add_argument("--target-plan-id", help="Defaults to TARGET_PLAN_ID or the source plan")
    parser.add_argument("--target-scenario-id", help="Defaults to TARGET_SCENARIO_ID or the source scenario")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; defaults to PLAN_ITEMS")
    add_download_arguments(parser)
    parser.add_argument(
        "--method",
        choices=UPLOAD_METHODS,
        help="Upload method; defaults to METHOD in the shared .env file",
    )
    parser.add_argument(
        "--calculation",
        choices=CALCULATION_METHODS,
        help="Calculation mode; defaults to CALCULATION in the shared .env file",
    )
    parser.add_argument(
        "--segment-member",
        action="append",
        default=[],
        metavar="SEGMENT_ID=DISPLAY_NAME",
        help="Override a target member when source schema and planContext cannot resolve it; may be repeated",
    )
    parser.add_argument("--single-cell-patch", action="store_true")
    parser.add_argument("--increment-item", help="Plan item to change in single-cell patch mode")
    parser.add_argument("--increment-by", help="Decimal amount for single-cell patch mode")
    parser.add_argument("--output", default="plan-round-trip.csv")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Upload after validation; supplied values replace target values for matching rows and items",
    )
    args = parser.parse_args()

    if bool(args.increment_item) != bool(args.increment_by):
        parser.error("--increment-item and --increment-by must be supplied together")
    if args.single_cell_patch != bool(args.increment_item):
        parser.error("--single-cell-patch requires --increment-item and --increment-by")
    try:
        increment = Decimal(args.increment_by) if args.increment_by else None
    except InvalidOperation:
        parser.error("--increment-by must be a decimal number")

    model_api, data_api = create_apis()
    download_options = resolve_download_options(args)
    source_plan_id = args.source_plan_id or os.getenv("SOURCE_PLAN_ID") or require_env("PLAN_ID")
    source_scenario_id = args.source_scenario_id or os.getenv("SOURCE_SCENARIO_ID") or require_env("SCENARIO_ID")
    target_plan_id = args.target_plan_id or os.getenv("TARGET_PLAN_ID") or source_plan_id
    target_scenario_id = args.target_scenario_id or os.getenv("TARGET_SCENARIO_ID") or None
    if target_scenario_id is None:
        if target_plan_id == source_plan_id:
            target_scenario_id = source_scenario_id
        else:
            raise SystemExit("Set TARGET_SCENARIO_ID or pass --target-scenario-id when the target plan differs")
    source_schema = get_plan_schema(model_api, source_plan_id)
    target_schema = (
        source_schema
        if target_plan_id == source_plan_id
        else get_plan_schema(model_api, target_plan_id)
    )
    plan_items = require_shared_plan_items(source_schema, target_schema, args.plan_items)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="planning-data-round-trip-") as scratch:
        source_raw_path = download_to_file(
            data_api, source_plan_id, source_scenario_id, plan_items,
            Path(scratch) / "source.csv", "text/csv, application/json",
            **download_options,
        )
        source_path, _target_fields = map_csv_to_schema(
            source_raw_path,
            output.with_name(f"{output.stem}-mapped.csv"),
            source_schema,
            target_schema,
            plan_items,
            args.segment_member,
        )

        if args.single_cell_patch:
            target_path = download_to_file(
                data_api, target_plan_id, target_scenario_id, plan_items,
                Path(scratch) / "target.csv", "text/csv, application/json",
                **download_options,
            )
            source_path, row_number = write_single_cell_patch(
                source_path,
                target_path,
                output,
                args.increment_item,
                increment,
                plan_items,
            )
            print(
                f"Prepared one-cell patch for {args.increment_item} in data row "
                f"{row_number}: {source_path}"
            )

    valid, response = validate_and_upload(
        data_api,
        target_plan_id,
        target_scenario_id,
        source_path,
        apply=args.apply,
        method=args.method,
        calculation=args.calculation,
        currency=download_options.get("currency"),
        target_tenant_id=download_options.get("target_tenant_id"),
    )
    print(f"Target validation/upload response: {response_summary(response)}")
    if not valid:
        raise SystemExit("Target validation reported errors; no upload was applied")
    print(
        f"{'Uploaded' if args.apply else 'Validated'} {source_path} for "
        f"plan {target_plan_id}, scenario {target_scenario_id}"
    )


if __name__ == "__main__":
    main()
