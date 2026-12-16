"""Set selected values to zero in a plan, or in a main plan and its subplans."""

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
    list_main_plan_and_subplans,
    print_plan_data_load_errors,
    read_csv,
    require_plan_items,
    response_summary,
    resolve_download_options,
    upload_policy,
    validate_and_upload,
)


def require_plan_item_columns(fieldnames, plan_item_ids):
    missing = [item_id for item_id in plan_item_ids if item_id not in fieldnames]
    if missing:
        raise ValueError("Downloaded CSV is missing plan item columns: " + ", ".join(missing))


def is_nonzero_value(value):
    value = (value or "").strip().replace(",", "")
    if not value:
        return False
    try:
        return Decimal(value) != 0
    except InvalidOperation:
        return True


def write_zero_csv(download_path, output_path, plan_item_ids):
    fieldnames, rows = read_csv(download_path)
    require_plan_item_columns(fieldnames, plan_item_ids)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            for item_id in plan_item_ids:
                row[item_id] = "0"
            writer.writerow(row)
    return output_path, len(rows)


def count_nonzero_values(csv_path, plan_item_ids):
    fieldnames, rows = read_csv(csv_path)
    require_plan_item_columns(fieldnames, plan_item_ids)

    counts = {}
    for item_id in plan_item_ids:
        counts[item_id] = sum(is_nonzero_value(row.get(item_id)) for row in rows)
    return counts


def row_key(row, key_names):
    return tuple(row.get(name) or "" for name in key_names)


def index_rows(rows, fieldnames, key_names):
    missing = [name for name in key_names if name not in fieldnames]
    if missing:
        raise ValueError("Cannot compare reset; row key columns are missing: " + ", ".join(missing))

    indexed = {}
    for row in rows:
        key = row_key(row, key_names)
        if key in indexed:
            raise ValueError("Cannot compare reset; duplicate period/segment row key")
        indexed[key] = row
    return indexed


def compare_reset_values(before_path, after_path, plan_item_ids):
    """Compare selected values on matching period and segment rows."""
    before_fields, before_rows = read_csv(before_path)
    after_fields, after_rows = read_csv(after_path)
    require_plan_item_columns(before_fields, plan_item_ids)
    require_plan_item_columns(after_fields, plan_item_ids)

    key_names = [
        name for name in before_fields
        if name not in plan_item_ids and not name.endswith(" (Display Name)")
    ]
    before_by_key = index_rows(before_rows, before_fields, key_names)
    after_by_key = index_rows(after_rows, after_fields, key_names)
    if before_by_key.keys() != after_by_key.keys():
        raise ValueError("Cannot compare reset; before and after row keys differ")

    changes = {}
    for item_id in plan_item_ids:
        stats = {"before_nonzero": 0, "became_zero": 0, "still_nonzero": 0, "became_nonzero": 0}
        for key, before_row in before_by_key.items():
            before_nonzero = is_nonzero_value(before_row.get(item_id))
            after_nonzero = is_nonzero_value(after_by_key[key].get(item_id))
            if before_nonzero:
                stats["before_nonzero"] += 1
                stats["still_nonzero" if after_nonzero else "became_zero"] += 1
            elif after_nonzero:
                stats["became_nonzero"] += 1
        changes[item_id] = stats
    return changes, len(after_rows)


def reset_plan(
    data_api, plan_id, scenario_id, plan_item_ids, before_path, zero_path, after_path, args, download_options
):
    """Download, zero every selected cell, validate, optionally upload, and verify."""
    before_path = download_to_file(
        data_api, plan_id, scenario_id, plan_item_ids, before_path,
        "text/csv, application/json", **download_options,
    )
    zero_path, row_count = write_zero_csv(before_path, zero_path, plan_item_ids)
    valid, response = validate_and_upload(
        data_api,
        plan_id,
        scenario_id,
        zero_path,
        apply=args.apply,
        method=args.method,
        calculation=args.calculation,
        currency=download_options.get("currency"),
        target_tenant_id=download_options.get("target_tenant_id"),
    )
    print(f"{plan_id}: {response_summary(response)}")
    print_plan_data_load_errors(f"{plan_id} plan data load", response.errors)
    if not valid:
        return "validation failed", "validation reported errors"
    if not args.apply:
        if response.errors:
            return "validation failed", "validation reported row errors"
        print(f"{plan_id}: validated zero file for {row_count} rows; pass --apply to upload")
        return "validated", None

    after_path = download_to_file(
        data_api, plan_id, scenario_id, plan_item_ids, after_path,
        "text/csv, application/json", **download_options,
    )
    changes, verified_rows = compare_reset_values(before_path, after_path, plan_item_ids)
    print(f"{plan_id}: post-upload comparison across {verified_rows} rows:")
    for item_id, stats in changes.items():
        print(
            f"  {item_id}: {stats['became_zero']} became zero, "
            f"{stats['still_nonzero']} remained nonzero, "
            f"{stats['became_nonzero']} became nonzero"
        )
    complete = not any(stats["still_nonzero"] or stats["became_nonzero"] for stats in changes.values())
    if complete:
        print(f"{plan_id}: post-upload check found all populated values are zero")
    else:
        print(f"{plan_id}: inspect remaining values in {after_path}")
    if not complete:
        return "incomplete", "selected values remain nonzero after upload"
    if response.errors:
        return "uploaded with errors", "one or more rows were rejected during upload"
    return "uploaded and verified", None


def download_and_report_non_writable_plan(
    data_api, plan, scenario_id, plan_items, destination, reason, download_options
):
    """Download current values for a locked plan and report nonzero item rows."""
    plan_id = plan.uuid
    path = download_to_file(
        data_api, plan_id, scenario_id, plan_items, destination,
        "text/csv, application/json", **download_options,
    )
    counts = count_nonzero_values(path, plan_items)
    nonzero = {item: count for item, count in counts.items() if count}
    detail = ", ".join(f"{item}: {count}" for item, count in nonzero.items()) or "none"
    print(
        f"Skipped {plan.display_name or plan_id} ({plan_id}): {reason}; "
        f"current nonzero values: {detail}"
    )
    return nonzero, detail


def run_one_plan(model_api, data_api, args, plan_id, scenario_id, download_options):
    details = model_api.plan_info_with_schema(plan_id, with_schema=True)
    if details.var_schema is None:
        raise RuntimeError(f"Plan details for {plan_id} returned no schema")
    if details.plan is None:
        raise RuntimeError(f"Plan details for {plan_id} returned no plan metadata for upload eligibility")
    plan_items = require_plan_items(
        details.var_schema, args.plan_items, all_items=args.all_plan_items
    )
    output = Path(args.output)
    before_path = output.with_name(f"{output.stem}-before-reset.csv")
    after_path = output.with_name(f"{output.stem}-after-reset.csv")

    can_upload, reason = upload_policy(details.plan)
    if not can_upload:
        nonzero, _ = download_and_report_non_writable_plan(
            data_api, details.plan, scenario_id, plan_items, before_path, reason, download_options
        )
        if args.apply and nonzero:
            raise SystemExit(f"{plan_id}: reset incomplete; plan is not writable and selected values remain nonzero")
        return

    status, error = reset_plan(
        data_api, plan_id, scenario_id, plan_items, before_path, output, after_path, args, download_options
    )
    if error:
        raise SystemExit(f"{plan_id}: {error}")
    print(f"{plan_id}: {status}")


def run_main_plan_and_subplans(model_api, data_api, args, main_plan_id, scenario_id, download_options):
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    processed_plans = 0
    failures = []

    for listed_plan in list_main_plan_and_subplans(model_api, main_plan_id):
        plan_id = listed_plan.uuid
        plan_name = listed_plan.display_name or plan_id
        try:
            scenario_uuid = find_scenario(listed_plan, scenario_id)
            details = model_api.plan_info_with_schema(plan_id, with_schema=True)
            plan = details.plan or listed_plan
            if details.var_schema is None:
                raise RuntimeError(f"Plan details for {plan_id} returned no schema")
            plan_items = require_plan_items(
                details.var_schema, args.plan_items, all_items=args.all_plan_items
            )
            can_upload, reason = upload_policy(plan)
            before_path = output_dir / f"{plan_id}-before-reset.csv"

            if not can_upload:
                nonzero, detail = download_and_report_non_writable_plan(
                    data_api, plan, scenario_uuid, plan_items, before_path, reason, download_options
                )
                if args.apply and nonzero:
                    failures.append((plan_id, "reset incomplete", f"skipped ({reason}); nonzero values: {detail}"))
                processed_plans += 1
                continue

            zero_path = output_dir / f"{plan_id}-zeroed.csv"
            after_path = output_dir / f"{plan_id}-after-reset.csv"
            status, error = reset_plan(
                data_api, plan_id, scenario_uuid, plan_items,
                before_path, zero_path, after_path, args, download_options,
            )
            print(f"{plan_name} ({plan_id}): {status}")
            processed_plans += 1
            if error:
                failures.append((plan_id, status, error))
        except (Exception, SystemExit) as error:
            failures.append((plan_id, "processing failed", str(error)))
            print(f"Failed {plan_name} ({plan_id}): {error}")

    mode = "reset" if args.apply else "validation"
    print(f"Main plan and subplans {mode}: {processed_plans} plan(s), {len(failures)} issue(s)")
    if failures:
        for plan_id, stage, message in failures:
            print(f"- {plan_id} ({stage}): {message}")
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-subplans", action="store_true", help="Process a main plan and its subplans")
    parser.add_argument("--plan-id", help="Plan ID; defaults to PLAN_ID in .env")
    parser.add_argument("--scenario-id", help="Scenario UUID; defaults to SCENARIO_ID in .env")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; required unless PLAN_ITEMS is set")
    parser.add_argument(
        "--all-plan-items",
        action="store_true",
        help="Reset every plan item listed in each plan's schema; overrides PLAN_ITEMS",
    )
    parser.add_argument("--method", choices=UPLOAD_METHODS, help="Upload method; defaults to METHOD")
    parser.add_argument("--calculation", choices=CALCULATION_METHODS, help="Calculation mode; defaults to CALCULATION")
    parser.add_argument("--output", default="plan-zeroed.csv", help="CSV output when resetting one plan")
    parser.add_argument(
        "--output-dir",
        default="plan-and-subplans-zero-reset",
        help="Output directory with --include-subplans",
    )
    parser.add_argument("--apply", action="store_true", help="Upload zeros after validation succeeds")
    add_download_arguments(parser)
    args = parser.parse_args()

    if args.all_plan_items and args.plan_items:
        parser.error("--all-plan-items cannot be combined with --plan-items")

    model_api, data_api = create_apis()
    download_options = resolve_download_options(args)
    plan_id = args.plan_id or os.getenv("PLAN_ID")
    scenario_id = args.scenario_id or os.getenv("SCENARIO_ID")
    if not plan_id:
        parser.error("Set --plan-id or PLAN_ID in .env")
    if not scenario_id:
        parser.error("Set --scenario-id or SCENARIO_ID in .env")

    if args.include_subplans:
        run_main_plan_and_subplans(model_api, data_api, args, plan_id, scenario_id, download_options)
    else:
        run_one_plan(model_api, data_api, args, plan_id, scenario_id, download_options)


if __name__ == "__main__":
    main()
