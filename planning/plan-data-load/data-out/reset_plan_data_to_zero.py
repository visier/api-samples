"""Submit zero values for selected plan items in one plan or a whole plan tree."""

import argparse
import csv
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "round-trip"))

from data_out_common import (
    add_download_arguments,
    CALCULATION_METHODS,
    UPLOAD_METHODS,
    create_apis,
    download_to_file,
    get_attr,
    get_plan_schema,
    require_env,
    require_plan_items,
    response_summary,
    resolve_download_options,
    validate_and_upload,
)
from download_plan_tree import list_plan_tree
from round_trip_plan_tree import scenario_for, upload_policy


def write_zero_csv(downloaded_path, output_path, plan_item_ids):
    with Path(downloaded_path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fieldnames = reader.fieldnames or []
        item_columns = {
            item_id: next(
                (column for column in fieldnames if column.lstrip("'") == item_id),
                None,
            )
            for item_id in plan_item_ids
        }
        missing = sorted(item_id for item_id, column in item_columns.items() if column is None)
        if missing:
            raise ValueError(f"Downloaded CSV is missing plan item columns: {', '.join(missing)}")
        rows = list(reader)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            for column in item_columns.values():
                row[column] = "0"
            writer.writerow(row)
    return output_path, len(rows)


def count_nonzero_values(csv_path, plan_item_ids):
    with Path(csv_path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    columns = {
        item_id: next(
            (column for column in fieldnames if column.lstrip("'") == item_id),
            None,
        )
        for item_id in plan_item_ids
    }
    missing = sorted(item_id for item_id, column in columns.items() if column is None)
    if missing:
        raise ValueError(f"Post-upload CSV is missing plan item columns: {', '.join(missing)}")

    remaining = {}
    for item_id, column in columns.items():
        count = 0
        for row in rows:
            value = (row.get(column) or "").lstrip("'").strip().replace(",", "")
            if not value:
                continue
            try:
                if Decimal(value) != 0:
                    count += 1
            except InvalidOperation:
                count += 1
        remaining[item_id] = count
    return remaining, len(rows)


def compare_reset_values(before_path, after_path, plan_item_ids):
    def load(path):
        with Path(path).open("r", newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            return reader.fieldnames or [], list(reader)

    def parse_value(raw):
        value = (raw or "").lstrip("'").strip().replace(",", "")
        if not value:
            return None
        try:
            return Decimal(value)
        except InvalidOperation:
            return value

    before_fields, before_rows = load(before_path)
    after_fields, after_rows = load(after_path)
    before_columns = {column.lstrip("'"): column for column in before_fields}
    after_columns = {column.lstrip("'"): column for column in after_fields}
    missing = [
        item_id for item_id in plan_item_ids
        if item_id not in before_columns or item_id not in after_columns
    ]
    if missing:
        raise ValueError("Cannot compare reset; missing item columns: " + ", ".join(missing))

    key_names = [
        column.lstrip("'")
        for column in before_fields
        if column.lstrip("'") not in plan_item_ids
        and not column.lstrip("'").endswith(" (Display Name)")
    ]

    def index_rows(rows, columns):
        indexed = {}
        for row in rows:
            key = tuple(
                (row.get(columns[name]) or "").lstrip("'")
                for name in key_names
            )
            if key in indexed:
                raise ValueError("Cannot compare reset; duplicate period/segment row key")
            indexed[key] = row
        return indexed

    before_by_key = index_rows(before_rows, before_columns)
    after_by_key = index_rows(after_rows, after_columns)
    if before_by_key.keys() != after_by_key.keys():
        raise ValueError("Cannot compare reset; before and after row keys differ")

    result = {}
    for item_id in plan_item_ids:
        stats = {
            "before_nonzero": 0,
            "became_zero": 0,
            "still_nonzero": 0,
            "became_nonzero": 0,
        }
        for key, before_row in before_by_key.items():
            before_value = parse_value(before_row.get(before_columns[item_id]))
            after_value = parse_value(after_by_key[key].get(after_columns[item_id]))
            before_nonzero = before_value not in (None, Decimal(0))
            after_nonzero = after_value not in (None, Decimal(0))
            if before_nonzero:
                stats["before_nonzero"] += 1
                stats["still_nonzero" if after_nonzero else "became_zero"] += 1
            elif after_nonzero:
                stats["became_nonzero"] += 1
        result[item_id] = stats
    return result, len(after_rows)


def scenario_for_single_plan(scenario_id):
    return scenario_id or require_env("SCENARIO_ID")


def run_single_plan(model_api, data_api, args):
    plan_id = args.plan_id or os.getenv("PLAN_ID") or require_env("PLAN_ID")
    scenario_id = scenario_for_single_plan(args.scenario_id)
    schema = get_plan_schema(model_api, plan_id)
    plan_item_ids = require_plan_items(schema, args.plan_items)

    output_path = Path(args.output)
    before_reset_path = output_path.with_name(f"{output_path.stem}-before-reset.csv")
    downloaded = download_to_file(
        data_api,
        plan_id,
        scenario_id,
        plan_item_ids,
        before_reset_path,
        "text/csv, application/json",
        **args.download_options,
    )
    zero_path, row_count = write_zero_csv(downloaded, output_path, plan_item_ids)
    valid, response = validate_and_upload(
        data_api,
        plan_id,
        scenario_id,
        zero_path,
        apply=args.apply,
        method=args.method,
        calculation=args.calculation,
        currency=args.download_options.get("currency"),
        target_tenant_id=args.download_options.get("target_tenant_id"),
    )
    print(f"{plan_id}: {response_summary(response)}")
    if not valid:
        raise RuntimeError("Zero-value CSV validation reported errors")
    if not args.apply:
        print(f"{plan_id}: validated zero file for {row_count} rows; pass --apply to upload")
        return

    after_path = output_path.with_name(f"{output_path.stem}-after-reset.csv")
    download_to_file(data_api, plan_id, scenario_id, plan_item_ids, after_path, "text/csv, application/json", **args.download_options)
    changes, verified_rows = compare_reset_values(before_reset_path, after_path, plan_item_ids)
    print_reset_result(plan_id, verified_rows, changes, after_path)


def print_reset_result(plan_id, row_count, changes, after_path):
    print(f"{plan_id}: post-upload comparison across {row_count} rows:")
    for item_id, stats in changes.items():
        print(
            f"  {item_id}: {stats['became_zero']} became zero, "
            f"{stats['still_nonzero']} remained nonzero, "
            f"{stats['became_nonzero']} became nonzero"
        )
    if not any(stats["still_nonzero"] or stats["became_nonzero"] for stats in changes.values()):
        print(f"{plan_id}: post-upload check found all populated values are zero")
    else:
        print(f"{plan_id}: inspect remaining values in {after_path}")


def run_tree(model_api, data_api, args):
    root_id = args.plan_id or os.getenv("PLAN_ID") or require_env("PLAN_ID")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    failures = []
    results = []

    for plan in list_plan_tree(model_api, root_id):
        plan_id = str(get_attr(plan, "uuid"))
        plan_name = str(get_attr(plan, "display_name", plan_id))
        is_main = not bool(
            get_attr(plan, "parent_plan_uuid") or get_attr(plan, "parentPlanUuid")
        )
        can_upload, reason = upload_policy(plan, is_main)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", plan_name).strip("_") or plan_id

        try:
            scenario_id = scenario_for(plan, args.scenario_name, is_main)
            schema = get_plan_schema(model_api, plan_id)
            plan_item_ids = require_plan_items(schema, args.plan_items)
            before_path = output_dir / f"{safe_name}-{plan_id}-before-reset.csv"
            downloaded = download_to_file(
                data_api,
                plan_id,
                scenario_id,
                plan_item_ids,
                before_path,
                "text/csv, application/json",
                **args.download_options,
            )

            if not can_upload:
                remaining, row_count = count_nonzero_values(downloaded, plan_item_ids)
                nonzero = {item: count for item, count in remaining.items() if count}
                detail = ", ".join(f"{item}: {count}" for item, count in nonzero.items()) or "none"
                print(f"Skipped {plan_name} ({plan_id}): {reason}; current nonzero values: {detail}")
                results.append((plan_id, "skipped", reason, nonzero))
                continue

            zero_path = output_dir / f"{safe_name}-{plan_id}-zeroed.csv"
            zero_path, submitted_rows = write_zero_csv(downloaded, zero_path, plan_item_ids)
            valid, response = validate_and_upload(
                data_api,
                plan_id,
                scenario_id,
                zero_path,
                apply=args.apply,
                method=args.method,
                calculation=args.calculation,
                currency=args.download_options.get("currency"),
                target_tenant_id=args.download_options.get("target_tenant_id"),
            )
            print(f"{plan_name} ({plan_id}): {response_summary(response)}")
            if not valid:
                failures.append((plan_id, "validation", str(response)))
                print(f"Validation failed; no zero upload for {plan_name} ({plan_id})")
                continue

            if not args.apply:
                print(f"Validated zeros for {plan_name} ({plan_id}) across {submitted_rows} rows")
                results.append((plan_id, "validated", reason, {}))
                continue

            after_path = output_dir / f"{safe_name}-{plan_id}-after-reset.csv"
            download_to_file(
                data_api,
                plan_id,
                scenario_id,
                plan_item_ids,
                after_path,
                "text/csv, application/json",
                **args.download_options,
            )
            changes, verified_rows = compare_reset_values(before_path, after_path, plan_item_ids)
            print_reset_result(plan_id, verified_rows, changes, after_path)
            results.append((plan_id, "uploaded", reason, changes))
        except (Exception, SystemExit) as error:
            failures.append((plan_id, "processing", str(error)))
            print(f"Failed {plan_name} ({plan_id}): {error}")

    print(f"Plan tree reset summary: {len(results)} plan(s) processed, {len(failures)} failure(s)")
    if failures:
        for plan_id, stage, message in failures:
            print(f"- {plan_id} ({stage}): {message}")
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", action="store_true", help="Walk PLAN_ID and its subplans")
    parser.add_argument("--plan-id", help="Plan ID, or main plan ID with --tree; defaults to PLAN_ID")
    parser.add_argument("--scenario-id", help="Scenario for single-plan mode; defaults to SCENARIO_ID")
    parser.add_argument("--scenario-name", help="Scenario display name to select on each tree plan")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; defaults to PLAN_ITEMS")
    parser.add_argument(
        "--method",
        choices=UPLOAD_METHODS,
        help="Upload method; defaults to METHOD in the shared .env file",
    )
    parser.add_argument(
        "--calculation",
        choices=CALCULATION_METHODS,
        help="How uploaded zeros affect parent/child rows; defaults to CALCULATION in .env",
    )
    parser.add_argument("--output", default="plan-zeroed.csv", help="Output CSV for single-plan mode")
    parser.add_argument("--output-dir", default="plan-tree-zero-reset", help="Output directory with --tree")
    parser.add_argument("--apply", action="store_true", help="Upload zeros after validation succeeds")
    add_download_arguments(parser)
    args = parser.parse_args()
    model_api, data_api = create_apis()
    args.download_options = resolve_download_options(args)
    if args.tree:
        run_tree(model_api, data_api, args)
    else:
        run_single_plan(model_api, data_api, args)


if __name__ == "__main__":
    main()
