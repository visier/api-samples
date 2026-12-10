"""Shared helpers for the Planning Data Out examples."""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from visier_platform_sdk import ApiClient, Configuration, DataModelApi, PlanDataLoadApi

UPLOAD_METHODS = ("STRICT_UPLOAD", "SKIP_ERRORS")
CALCULATION_METHODS = ("NONE", "ROLLUP", "DISTRIBUTE")


def add_download_arguments(parser):
    """Add common Data Out download options to a sample command."""
    parser.add_argument("--period-start", help="Inclusive period start; defaults to PERIOD_START")
    parser.add_argument("--period-end", help="Inclusive period end; defaults to PERIOD_END")
    parser.add_argument("--currency", help="ISO 4217 currency; defaults to CURRENCY")
    parser.add_argument(
        "--sanitize-formulas",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sanitize formulas in downloaded data (default: enabled; .env: SANITIZE_FORMULAS)",
    )
    parser.add_argument("--target-tenant-id", help="Target tenant; defaults to TARGET_TENANT_ID")


def resolve_download_options(args):
    """Resolve download options, with explicit CLI values taking precedence."""
    def selected(cli_value, env_name):
        return cli_value if cli_value is not None else os.getenv(env_name) or None

    sanitize = getattr(args, "sanitize_formulas", None)
    if sanitize is None:
        raw = os.getenv("SANITIZE_FORMULAS", "true").strip().lower()
        if raw not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
            raise ValueError("SANITIZE_FORMULAS must be a boolean")
        sanitize = raw in {"true", "1", "yes", "on"}

    from datetime import date

    def selected_date(cli_value, env_name):
        value = selected(cli_value, env_name)
        if value is None:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise ValueError(f"{env_name} and its CLI option must use YYYY-MM-DD") from error

    options = {
        "period_start": selected_date(getattr(args, "period_start", None), "PERIOD_START"),
        "period_end": selected_date(getattr(args, "period_end", None), "PERIOD_END"),
        "currency": selected(getattr(args, "currency", None), "CURRENCY"),
        "sanitize_formulas": sanitize,
        "target_tenant_id": selected(getattr(args, "target_tenant_id", None), "TARGET_TENANT_ID"),
    }
    return {key: value for key, value in options.items() if value is not None}


def create_apis():
    shared_env = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(shared_env)
    # The Data In sample uses VISIER_API; the monolithic SDK uses VISIER_APIKEY.
    config_values = dict(os.environ)
    if not config_values.get("VISIER_APIKEY") and config_values.get("VISIER_API"):
        config_values["VISIER_APIKEY"] = config_values["VISIER_API"]
    config = Configuration.from_dict(config_values)
    client = ApiClient(config)
    return DataModelApi(client), PlanDataLoadApi(client)


def require_env(name):
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"Set {name} in your environment or .env file")
    return value


def get_attr(value, name, default=None):
    """Read a generated SDK model field or a dictionary field."""
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def parse_plan_items(value):
    return [item.strip() for item in value.split(",") if item.strip()]


def get_plan_schema(model_api, plan_id):
    """Fetch a plan and its schema through the documented plan-details endpoint."""
    details = model_api.plan_info_with_schema(plan_id, with_schema=True)
    schema = get_attr(details, "var_schema")
    if schema is None:
        raise RuntimeError(f"Plan details for {plan_id} returned no schema")
    return schema


def schema_plan_item_ids(schema):
    return [
        str(get_attr(item, "id"))
        for item in (get_attr(schema, "plan_items", []) or [])
        if get_attr(item, "id")
    ]


def require_plan_items(schema, explicit=None):
    """Use requested item IDs or default to every item listed in the schema."""
    value = explicit or os.getenv("PLAN_ITEMS")
    items = parse_plan_items(value or "") if value else schema_plan_item_ids(schema)
    if not items:
        raise SystemExit("Plan schema returned no editable plan items")

    available = set(schema_plan_item_ids(schema))
    missing = [item for item in items if item not in available]
    if missing:
        raise SystemExit(
            "Plan schema does not contain the requested item(s): " + ", ".join(missing)
        )
    return items


def require_shared_plan_items(source_schema, target_schema, explicit=None):
    """Resolve item selection from source schema and ensure target supports it."""
    items = require_plan_items(source_schema, explicit)
    target_items = set(schema_plan_item_ids(target_schema))
    missing = [item for item in items if item not in target_items]
    if missing:
        raise SystemExit(
            "Target plan schema does not contain the requested item(s): "
            + ", ".join(missing)
        )
    return items


def normalize_csv_label(value):
    """Remove the literal apostrophe marker emitted in downloaded CSV labels."""
    return str(value or "").lstrip("'")


def schema_segment_levels(schema):
    return get_attr(schema, "plan_segment_levels", []) or []


def _segment_parts(level):
    level_id = str(get_attr(level, "id", ""))
    dimension_id = str(get_attr(level, "segment_id", "") or level_id.partition(".")[0])
    level_name = level_id.partition(".")[2]
    return dimension_id, level_name


def _schema_members_by_level(schema):
    return {
        str(get_attr(group, "segment_level_id")): list(get_attr(group, "members", []) or [])
        for group in (get_attr(schema, "plan_segment_level_members", []) or [])
    }


def _context_member_for_level(schema, target_level):
    context = get_attr(schema, "plan_context")
    member_path = get_attr(context, "member_path", []) if context else []
    dimension_id, level_name = _segment_parts(target_level)
    matches = [
        member for member in member_path
        if str(get_attr(member, "dimension_id", "")) == dimension_id
        and str(get_attr(member, "level_id", "")) == level_name
    ]
    if len(matches) > 1:
        raise ValueError(f"Plan context has ambiguous members for {get_attr(target_level, 'id')}")
    return matches[0] if matches else None


def map_csv_to_schema(
    source_path,
    destination,
    source_schema,
    target_schema,
    item_ids,
    explicit_mappings=None,
):
    """Map source rows to target schema, filling missing levels from planContext."""
    import csv

    source_fields, source_rows = read_csv_fields(source_path)
    source_columns = {normalize_csv_label(name): name for name in source_fields}
    source_levels = {str(get_attr(level, "id")): level for level in schema_segment_levels(source_schema)}
    target_levels = schema_segment_levels(target_schema)
    target_level_ids = [str(get_attr(level, "id")) for level in target_levels]
    target_items = list(item_ids)
    target_fields = ["periodId", *target_level_ids, *target_items]

    extra_source_levels = sorted(set(source_levels) - set(target_level_ids))
    if extra_source_levels:
        raise ValueError(
            "Source schema has segment level(s) absent from target schema: "
            + ", ".join(extra_source_levels)
        )

    explicit_by_level = {}
    for mapping in explicit_mappings or []:
        segment_id, separator, display_name = mapping.partition("=")
        segment_id, display_name = segment_id.strip(), display_name.strip()
        if not separator or not segment_id or not display_name:
            raise ValueError(f"Invalid segment mapping {mapping!r}; use SEGMENT_ID=DISPLAY_NAME")
        explicit_by_level[segment_id] = display_name

    unknown_overrides = sorted(set(explicit_by_level) - set(target_level_ids))
    if unknown_overrides:
        raise ValueError(
            "Segment override references target level(s) absent from schema: "
            + ", ".join(unknown_overrides)
        )

    source_members = _schema_members_by_level(source_schema)
    target_members = _schema_members_by_level(target_schema)
    assignments = {}
    for target_level in target_levels:
        level_id = str(get_attr(target_level, "id"))
        source_level = source_levels.get(level_id)
        if source_level is not None:
            if level_id in explicit_by_level:
                raise ValueError(
                    f"Segment override for {level_id} is unnecessary; the source already has that level"
                )
            source_member_by_id = {
                str(get_attr(member, "id")): member
                for member in source_members.get(level_id, [])
            }
            target_members_by_id = {
                str(get_attr(member, "id")): member
                for member in target_members.get(level_id, [])
            }
            target_members_by_name = {}
            for member in target_members.get(level_id, []):
                target_members_by_name.setdefault(
                    normalize_csv_label(get_attr(member, "display_name")), []
                ).append(member)

            def map_member(
                member_id,
                source_member_by_id=source_member_by_id,
                target_members_by_id=target_members_by_id,
                target_members_by_name=target_members_by_name,
                level_id=level_id,
            ):
                member_id = normalize_csv_label(member_id)
                if not member_id or member_id in target_members_by_id:
                    return member_id
                source_member = source_member_by_id.get(member_id)
                if source_member is None:
                    raise ValueError(
                        f"Source row has unknown member {member_id!r} for {level_id}"
                    )
                display_name = normalize_csv_label(get_attr(source_member, "display_name"))
                candidates = target_members_by_name.get(display_name, [])
                if len(candidates) != 1:
                    raise ValueError(
                        f"Cannot uniquely map {level_id} member {display_name!r} from schema; "
                        f"found {len(candidates)} target members"
                    )
                return str(get_attr(candidates[0], "id"))

            assignments[level_id] = ("column", level_id, map_member)
            continue

        if level_id in explicit_by_level:
            name = explicit_by_level[level_id]
            matches = [
                member for member in target_members.get(level_id, [])
                if normalize_csv_label(get_attr(member, "display_name")) == name
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"Expected one target schema member named {name!r} for {level_id}; "
                    f"found {len(matches)}"
                )
            assignments[level_id] = ("constant", str(get_attr(matches[0], "id")), None)
            continue

        context_member = _context_member_for_level(source_schema, target_level)
        if context_member is None:
            raise ValueError(
                f"Target schema requires {level_id}, but it is neither a source segment "
                "column nor present in the source planContext"
            )
        context_id = str(get_attr(context_member, "member_id", ""))
        if context_id and target_members.get(level_id):
            known_ids = {str(get_attr(member, "id")) for member in target_members[level_id]}
            if context_id not in known_ids:
                raise ValueError(
                    f"Source planContext member {context_id!r} is not in target schema for {level_id}"
                )
        assignments[level_id] = ("constant", context_id, None)

    missing_columns = [
        name for name in ("periodId", *source_levels.keys(), *target_items)
        if name not in source_columns
    ]
    if missing_columns:
        raise ValueError("Source CSV is missing schema columns: " + ", ".join(missing_columns))

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=target_fields)
        writer.writeheader()
        for source_row in source_rows:
            row = {"periodId": source_row[source_columns["periodId"]]}
            for level_id, (kind, value, mapper) in assignments.items():
                if kind == "column":
                    member_id = source_row[source_columns[value]]
                    row[level_id] = mapper(member_id)
                else:
                    row[level_id] = value
            for item_id in target_items:
                row[item_id] = source_row[source_columns[item_id]]
            writer.writerow(row)
    return destination, target_fields


def read_csv_fields(path):
    import csv

    with Path(path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        return reader.fieldnames or [], list(reader)


def download_to_file(api, plan_id, scenario_id, plan_items, destination, accept, **download_options):
    """Download a plan data file and write it to disk."""
    response = api.plan_data_download_without_preload_content(
        plan_id,
        scenario_id,
        plan_item=plan_items,
        **download_options,
        _headers={"Accept": accept},
    )
    if response.status != 200:
        raise RuntimeError(f"Download failed: HTTP {response.status}: {response.data!r}")

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as output:
        for chunk in response.stream(amt=64 * 1024, decode_content=True):
            if chunk:
                output.write(chunk)
    return path


def resolve_upload_settings(method=None, calculation=None):
    """Resolve Data Out settings from CLI arguments, then the shared .env file."""
    selected_method = str(method if method is not None else os.getenv("METHOD", "SKIP_ERRORS")).upper()
    selected_calculation = str(calculation if calculation is not None else os.getenv("CALCULATION", "NONE")).upper()
    if selected_method not in UPLOAD_METHODS:
        raise ValueError(
            "METHOD must be one of " + ", ".join(UPLOAD_METHODS)
        )
    if selected_calculation not in CALCULATION_METHODS:
        raise ValueError(
            "CALCULATION must be one of " + ", ".join(CALCULATION_METHODS)
        )
    return selected_method, selected_calculation


def validate_and_upload(
    api,
    plan_id,
    scenario_id,
    csv_path,
    apply=False,
    method=None,
    calculation=None,
    currency=None,
    target_tenant_id=None,
):
    """Validate a CSV and optionally upload it using the selected Data Out method."""
    selected_method, selected_calculation = resolve_upload_settings(method, calculation)
    payload = Path(csv_path).read_bytes()
    upload_options = {"file": payload, "calculation": selected_calculation}
    if currency:
        upload_options["currency"] = currency
    if target_tenant_id:
        upload_options["target_tenant_id"] = target_tenant_id
    validation = api.plan_data_upload(
        plan_id,
        scenario_id,
        method="VALIDATE",
        **upload_options,
    )
    errors = get_attr(validation, "errors") or []
    if errors and selected_method == "STRICT_UPLOAD":
        return False, validation
    if not apply:
        return True, validation

    result = api.plan_data_upload(
        plan_id,
        scenario_id,
        method=selected_method,
        **upload_options,
    )
    return True, result


def response_summary(response):
    errors = get_attr(response, "errors") or []
    return (
        f"updated_cells_count={get_attr(response, 'updated_cells_count')}, "
        f"potential_updated_cells_count={get_attr(response, 'potential_updated_cells_count')}, "
        f"errors={len(errors)}"
    )
