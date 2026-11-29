"""Single source of truth for submission form requirements."""
import json
from pathlib import Path

POLICY = json.loads((Path(__file__).parent / "rules/java_mybatis_sql_v1.json").read_text(encoding="utf-8"))


def value_at(data, path):
    for part in path.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def present(value):
    return bool(value.strip()) if isinstance(value, str) else value is not None and value != []


def missing(group, data):
    return [p for p in POLICY["required_fields"][group] if not present(value_at(data, p))]
