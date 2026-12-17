"""Download a main plan and its subplans, validate writable plans, and optionally upload."""

import argparse
import csv
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..plan_data_load_common import (
    CALCULATION_METHODS,
    UPLOAD_METHODS,
    add_download_arguments,
    create_apis,
    download_to_file,
    find_scenario,
    get_plan_schema,
    list_main_plan_and_subplans,
    print_plan_data_load_errors,
    read_csv,
    require_plan_items,
    response_summary,
    resolve_download_options,
    resolve_upload_settings,
    upload_policy,
    validate_and_upload,
)


def scenario_for_plan(plan, requested_scenario_id):
    scenario_id = find_scenario(plan, requested_scenario_id)
    if plan.parent_plan_uuid:
        for collaboration in plan.collaborations or []:
            if (collaboration.status or "").lower() == "open":
                if collaboration.scenario_id != scenario_id:
                    raise ValueError(
                        f"Plan {plan.uuid} is in collaboration; use scenario {collaboration.scenario_id}"
                    )
                break
    return scenario_id


def increment_first_numeric_cell(csv_path, item_id, increment):
    """Increment the first numeric value in one plan-item column."""
    fieldnames, rows = read_csv(csv_path)
    if item_id not in fieldnames:
        raise ValueError(f"CSV has no column for plan item {item_id}")

    for row_number, row in enumerate(rows, start=1):
        raw_value = (row.get(item_id) or "").strip()
        if not raw_value:
            continue
        try:
            row[item_id] = format(Decimal(raw_value) + increment, "f")
        except InvalidOperation:
            continue
        with Path(csv_path).open("w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(target, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return row_number
    raise ValueError(f"CSV has no numeric values for plan item {item_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-id", help="Main plan ID; defaults to PLAN_ID in .env")
    parser.add_argument("--scenario-id", help="Scenario UUID to use on each plan; defaults to SCENARIO_ID")
    parser.add_argument("--output-dir", default="plan-and-subplans-round-trip")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; required unless PLAN_ITEMS is set")
    add_download_arguments(parser)
    parser.add_argument("--method", choices=UPLOAD_METHODS, help="Upload method; defaults to METHOD in .env")
    parser.add_argument(
        "--calculation",
        choices=CALCULATION_METHODS,
        help="Calculation mode; defaults to CALCULATION in .env",
    )
    parser.add_argument("--increment-item", help="Plan item to increment in each writable plan")
    parser.add_argument("--increment-by", help="Decimal increment used with --increment-item")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Upload each writable plan whose file passes its validation",
    )
    args = parser.parse_args()

    if bool(args.increment_item) != bool(args.increment_by):
        parser.error("--increment-item and --increment-by must be provided together")
    try:
        increment = Decimal(args.increment_by) if args.increment_by else None
    except InvalidOperation:
        parser.error("--increment-by must be a decimal number")

    model_api, data_api = create_apis()
    main_plan_id = args.plan_id or os.getenv("PLAN_ID")
    if not main_plan_id:
        parser.error("Set --plan-id or PLAN_ID in .env")
    scenario_id = args.scenario_id or os.getenv("SCENARIO_ID")
    if not scenario_id:
        parser.error("Set --scenario-id or SCENARIO_ID in .env")
    download_options = resolve_download_options(args)

    records = []
    failures = []
    for plan in list_main_plan_and_subplans(model_api, main_plan_id):
        plan_id = plan.uuid
        can_upload, reason = upload_policy(plan)
        try:
            selected_scenario_id = scenario_for_plan(plan, scenario_id)
        except ValueError as error:
            failures.append((plan_id, "scenario", str(error)))
            print(f"Scenario selection failed for {plan_id}: {error}")
            continue

        destination = Path(args.output_dir) / f"{plan_id}.csv"
        try:
            plan_items = require_plan_items(get_plan_schema(model_api, plan_id), args.plan_items)
            path = download_to_file(
                data_api,
                plan_id,
                selected_scenario_id,
                plan_items,
                destination,
                "text/csv, application/json",
                **download_options,
            )
        except Exception as error:
            failures.append((plan_id, "download", str(error)))
            print(f"Download failed for {plan.display_name or plan_id} ({plan_id}): {error}")
            continue

        if can_upload and args.increment_item:
            try:
                row_number = increment_first_numeric_cell(path, args.increment_item, increment)
            except Exception as error:
                failures.append((plan_id, "edit", str(error)))
                print(f"Edit failed for {plan_id}: {error}")
                continue
            print(f"Incremented {args.increment_item} by {increment} in data row {row_number} for {plan_id}")

        records.append((plan, selected_scenario_id, path, can_upload))
        mode = "download and validate" if can_upload else f"download only ({reason})"
        print(f"Downloaded {plan.display_name or plan_id} -> {path}; {mode}")

    validated_records = []
    for plan, selected_scenario_id, path, can_upload in records:
        if not can_upload:
            continue
        plan_id = plan.uuid
        try:
            valid, response = validate_and_upload(
                data_api,
                plan_id,
                selected_scenario_id,
                path,
                method=args.method,
                calculation=args.calculation,
                currency=download_options.get("currency"),
                target_tenant_id=download_options.get("target_tenant_id"),
            )
        except Exception as error:
            failures.append((plan_id, "validation", str(error)))
            print(f"Validation failed for {plan_id}: {error}")
            continue
        print(f"Validated {path} for {plan_id}: {response_summary(response)}")
        if response.errors:
            print_plan_data_load_errors(f"Validation for plan {plan_id}", response.errors)
            failures.append((plan_id, "validation", f"{len(response.errors)} row error(s)"))
        if valid:
            validated_records.append((plan, selected_scenario_id, path))
        elif not response.errors:
            failures.append((plan_id, "validation", "validation rejected the file"))

    if args.apply:
        method, calculation = resolve_upload_settings(args.method, args.calculation)
        for plan, selected_scenario_id, path in validated_records:
            plan_id = plan.uuid
            try:
                response = data_api.plan_data_upload(
                    plan_id,
                    selected_scenario_id,
                    method=method,
                    calculation=calculation,
                    file=Path(path).read_bytes(),
                    currency=download_options.get("currency"),
                    target_tenant_id=download_options.get("target_tenant_id"),
                )
                print(
                    f"Uploaded {path} to plan {plan_id}, scenario {selected_scenario_id}: "
                    f"{response_summary(response)}"
                )
                if response.errors:
                    print_plan_data_load_errors(f"Upload for plan {plan_id}", response.errors)
                    failures.append((plan_id, "upload", f"{len(response.errors)} row error(s)"))
            except Exception as error:
                failures.append((plan_id, "upload", str(error)))
                print(f"Upload failed for {plan_id}: {error}")
    elif records:
        print("Downloads and validations are complete. Pass --apply to upload validated CSVs to writable plans.")

    if failures:
        print("Main plan and subplans run completed with failures:")
        for plan_id, stage, message in failures:
            print(f"- {plan_id} ({stage}): {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
