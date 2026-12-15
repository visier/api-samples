"""Download plan data and validate or upload it to a target plan."""

import argparse
import csv
import os
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..plan_data_load_common import (
    CALCULATION_METHODS,
    UPLOAD_METHODS,
    add_download_arguments,
    create_apis,
    download_to_file,
    get_plan_schema,
    require_plan_items,
    response_summary,
    resolve_download_options,
    validate_and_upload,
)


def read_csv(path):
    with Path(path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        return reader.fieldnames or [], list(reader)


def normalize_csv_label(value):
    """Downloaded CSV labels and member IDs can start with a literal apostrophe."""
    return str(value or "").lstrip("'")


def map_csv_to_schema(source_path, destination, source_schema, target_schema, plan_item_ids, explicit_mappings):
    """Map a downloaded CSV to the target plan's segment schema.

    A source segment level must exist in the target. For shared levels, member IDs
    are preserved when possible and otherwise matched by a unique display name.
    Target-only levels must resolve to one target member from plan context or an
    explicit ``SEGMENT_ID=DISPLAY_NAME`` override. Ambiguous mappings stop here;
    the script never guesses which target row should receive source values.
    """
    source_fields, source_rows = read_csv(source_path)
    source_columns = {normalize_csv_label(name): name for name in source_fields}

    # 1. Check that every source segment can be represented by the target schema.
    source_level_list = source_schema.plan_segment_levels or []
    if any(not level.id for level in source_level_list):
        raise ValueError("Source schema has a segment level without an ID")
    source_levels = {level.id: level for level in source_level_list}
    target_levels = target_schema.plan_segment_levels or []
    target_level_ids = [level.id for level in target_levels]
    if not all(target_level_ids):
        raise ValueError("Target schema has a segment level without an ID")
    target_fields = ["periodId", *target_level_ids, *plan_item_ids]

    extra_source_levels = sorted(set(source_levels) - set(target_level_ids))
    if extra_source_levels:
        raise ValueError("Source schema has segment levels absent from target: " + ", ".join(extra_source_levels))

    explicit_by_level = {}
    for mapping in explicit_mappings:
        level_id, separator, display_name = mapping.partition("=")
        level_id, display_name = level_id.strip(), display_name.strip()
        if not separator or not level_id or not display_name:
            raise ValueError(f"Invalid segment mapping {mapping!r}; use SEGMENT_ID=DISPLAY_NAME")
        if level_id in explicit_by_level:
            raise ValueError(f"More than one segment override was provided for {level_id}")
        explicit_by_level[level_id] = display_name
    unknown_levels = sorted(set(explicit_by_level) - set(target_level_ids))
    if unknown_levels:
        raise ValueError("Segment override references levels absent from target: " + ", ".join(unknown_levels))

    # 2. Resolve each target level using shared members, plan context, or an override.
    source_members = {
        group.segment_level_id: group.members or []
        for group in source_schema.plan_segment_level_members or []
    }
    target_members = {
        group.segment_level_id: group.members or []
        for group in target_schema.plan_segment_level_members or []
    }

    # Prepare member lookups once, then use them for every source CSV row.
    member_lookups_by_level = {}
    constant_members = {}

    for target_level in target_levels:
        level_id = target_level.id
        if level_id in source_levels:
            # Keep member IDs that exist in both plans; map the rest by a unique target display name.
            if level_id in explicit_by_level:
                raise ValueError(f"Segment override for {level_id} is unnecessary; the source already has that level")
            source_by_id = {member.id: member for member in source_members.get(level_id, [])}
            target_by_id = {member.id for member in target_members.get(level_id, [])}
            target_by_name = {}
            for member in target_members.get(level_id, []):
                target_by_name.setdefault(normalize_csv_label(member.display_name), []).append(member)
            member_lookups_by_level[level_id] = (source_by_id, target_by_id, target_by_name)
            continue

        # This target level is absent from the source. Use the requested member or the source plan context.
        if level_id in explicit_by_level:
            display_name = explicit_by_level[level_id]
            matches = [
                member for member in target_members.get(level_id, [])
                if normalize_csv_label(member.display_name) == display_name
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"Expected one target member named {display_name!r} for {level_id}; "
                    f"found {len(matches)}"
                )
            constant_members[level_id] = matches[0].id
            continue

        dimension_id = target_level.segment_id
        if not dimension_id:
            raise ValueError(f"Target schema has no dimension ID for segment level {level_id}")
        level_name = level_id.partition(".")[2]
        context = source_schema.plan_context
        context_members = [
            member for member in (context.member_path if context else [])
            if member.dimension_id == dimension_id and member.level_id == level_name
        ]
        if len(context_members) != 1:
            raise ValueError(
                f"Target schema requires {level_id}; source plan context has {len(context_members)} matching members"
            )
        context_member_id = context_members[0].member_id
        target_member_ids = {member.id for member in target_members.get(level_id, [])}
        if target_member_ids and context_member_id not in target_member_ids:
            raise ValueError(
                f"Source plan context member {context_member_id!r} is not in target schema for {level_id}"
            )
        constant_members[level_id] = context_member_id or ""

    # 3. Confirm the export has every required source column, then write target rows.
    required_source_columns = ["periodId", *source_levels, *plan_item_ids]
    missing_columns = [name for name in required_source_columns if name not in source_columns]
    if missing_columns:
        raise ValueError("Source CSV is missing schema columns: " + ", ".join(missing_columns))

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=target_fields)
        writer.writeheader()
        for source_row in source_rows:
            row = {"periodId": source_row[source_columns["periodId"]]}
            for level_id, (source_by_id, target_by_id, target_by_name) in member_lookups_by_level.items():
                member_id = normalize_csv_label(source_row[source_columns[level_id]])
                if member_id and member_id not in target_by_id:
                    source_member = source_by_id.get(member_id)
                    if source_member is None:
                        raise ValueError(f"Source row has unknown member {member_id!r} for {level_id}")
                    member_name = normalize_csv_label(source_member.display_name)
                    matches = target_by_name.get(member_name, [])
                    if len(matches) != 1:
                        raise ValueError(
                            f"Cannot uniquely map {level_id} member {member_name!r}; "
                            f"found {len(matches)} target members"
                        )
                    member_id = matches[0].id
                row[level_id] = member_id
            row.update(constant_members)
            row.update({item_id: source_row[source_columns[item_id]] for item_id in plan_item_ids})
            writer.writerow(row)
    return destination


def write_single_cell_patch(source_path, target_path, destination, item_id, increment, item_ids):
    """Write one target row with its current value plus the requested increment."""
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

    def row_key(row, columns):
        return tuple(normalize_csv_label(row[columns[name]]) for name in key_names)

    target_rows_by_key = {}
    for row in target_rows:
        key = row_key(row, target_columns)
        if key in target_rows_by_key:
            raise SystemExit("Target export has duplicate period/segment keys; patch is ambiguous")
        target_rows_by_key[key] = row

    selected = None
    for row_number, source_row in enumerate(source_rows, start=1):
        key = row_key(source_row, source_columns)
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
    parser.add_argument("--plan-items", help="Comma-separated item IDs; required unless PLAN_ITEMS is set")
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
    source_plan_id = args.source_plan_id or os.getenv("SOURCE_PLAN_ID") or os.getenv("PLAN_ID")
    source_scenario_id = args.source_scenario_id or os.getenv("SOURCE_SCENARIO_ID") or os.getenv("SCENARIO_ID")
    if not source_plan_id:
        parser.error("Set --source-plan-id, SOURCE_PLAN_ID, or PLAN_ID in .env")
    if not source_scenario_id:
        parser.error("Set --source-scenario-id, SOURCE_SCENARIO_ID, or SCENARIO_ID in .env")
    target_plan_id = args.target_plan_id or os.getenv("TARGET_PLAN_ID") or source_plan_id
    target_scenario_id = args.target_scenario_id or os.getenv("TARGET_SCENARIO_ID")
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
    plan_items = require_plan_items(source_schema, args.plan_items)
    target_items = {item.id for item in target_schema.plan_items or [] if item.id}
    missing_items = [item for item in plan_items if item not in target_items]
    if missing_items:
        raise SystemExit("Target plan schema does not contain the requested item(s): " + ", ".join(missing_items))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="planning-data-round-trip-") as scratch:
        source_raw_path = download_to_file(
            data_api, source_plan_id, source_scenario_id, plan_items,
            Path(scratch) / "source.csv", "text/csv, application/json",
            **download_options,
        )
        source_path = map_csv_to_schema(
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
