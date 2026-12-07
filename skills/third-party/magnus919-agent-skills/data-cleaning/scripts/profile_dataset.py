#!/usr/bin/env python3
"""Dependency-free, read-only first-pass profiler for CSV/TSV/JSONL."""
import argparse
import csv
import hashlib
import io
import json
import math
import pathlib
import sys
from collections import Counter


def _freeze(value):
    """Return a type-preserving hashable key for nested JSON/scalar values."""
    if isinstance(value, dict):
        return ("dict", tuple(sorted((str(k), _freeze(v)) for k, v in value.items())))
    if isinstance(value, list):
        return ("list", tuple(_freeze(v) for v in value))
    return (type(value).__name__, value)


def _display_value(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def _delimiter(text, requested):
    if requested is not None:
        if len(requested) != 1:
            raise ValueError("--delimiter must be a single character")
        return requested
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters=",\t;|").delimiter
    except csv.Error:
        return ","


def load(path, delimiter=None, max_rows=None):
    p = pathlib.Path(path)
    raw = p.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    rows = []
    sampled = False
    if p.suffix.lower() in (".jsonl", ".ndjson"):
        headers = set()
        for line_number, line in enumerate(io.StringIO(text), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at line {line_number}: {exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"JSONL line {line_number} is not an object")
            if max_rows is not None and len(rows) >= max_rows:
                sampled = True
                break
            rows.append(record)
            headers.update(record)
        headers = sorted(headers)
        rows = [{h: record.get(h) for h in headers} for record in rows]
    else:
        sample = text[:8192]
        delim = _delimiter(sample, delimiter)
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delim)
        headers = list(reader.fieldnames or [])
        dup_headers = sorted({h for h in headers if headers.count(h) > 1})
        if dup_headers:
            raise ValueError(f"duplicate CSV column header(s): {', '.join(repr(h) for h in dup_headers)}")
        for record in reader:
            if None in record:
                raise ValueError(f"row {len(rows) + 2} has extra columns beyond header")
            if max_rows is not None and len(rows) >= max_rows:
                sampled = True
                break
            rows.append(record)
    return p, digest, headers, rows, sampled


def profile(path, delimiter=None, max_rows=None, include_values=False):
    p, digest, headers, rows, sampled = load(path, delimiter, max_rows)
    columns = {}
    for header in headers:
        values = [record.get(header) for record in rows]
        nonempty = [value for value in values if value not in (None, "")]
        missing = sum(value in (None, "") for value in values)
        numbers = []
        for value in nonempty:
            try:
                parsed = float(str(value).strip())
                if math.isfinite(parsed):
                    numbers.append(parsed)
            except (TypeError, ValueError):
                pass
        field = {
            "rows": len(values),
            "missing": missing,
            "missing_fraction": (missing / len(values) if values else 0),
            "distinct": len({_freeze(v) for v in nonempty}),
            "numeric_parse_fraction": (len(numbers) / len(nonempty) if nonempty else 0),
            "min": min(numbers) if numbers else None,
            "max": max(numbers) if numbers else None,
        }
        if include_values:
            frozen_counts = Counter(_freeze(v) for v in nonempty)
            exemplars = {}
            for v in nonempty:
                fk = _freeze(v)
                if fk not in exemplars:
                    exemplars[fk] = v
            field["top_values"] = [[exemplars[fk], cnt] for fk, cnt in frozen_counts.most_common(5)]
        columns[header] = field
    tuples = [tuple(_freeze(record.get(header)) for header in headers) for record in rows]
    duplicate_rows = sum(count - 1 for count in Counter(tuples).values() if count > 1)
    return {
        "file": str(p),
        "sha256": digest,
        "rows_profiled": len(rows),
        "sampled": sampled,
        "columns": headers,
        "duplicate_rows_in_profile": duplicate_rows,
        "fields": columns,
    }


def main():
    parser = argparse.ArgumentParser(description="Profile CSV, TSV, or JSONL without modifying input.")
    parser.add_argument("input")
    parser.add_argument("--output", default="-")
    parser.add_argument("--delimiter")
    parser.add_argument("--max-rows", type=int)
    parser.add_argument("--include-values", action="store_true", help="Include raw top values; off by default for privacy.")
    args = parser.parse_args()
    if args.max_rows is not None and args.max_rows < 1:
        parser.error("--max-rows must be a positive integer")
    if args.delimiter is not None and len(args.delimiter) != 1:
        parser.error("--delimiter must be a single character")
    try:
        input_path = pathlib.Path(args.input).resolve(strict=True)
        if args.output != "-":
            output_path = pathlib.Path(args.output).resolve()
            if output_path.exists() and input_path.samefile(output_path):
                print("Error: --output must not overwrite or alias the input", file=sys.stderr)
                return 2
        result = profile(input_path, args.delimiter, args.max_rows, args.include_values)
    except (OSError, UnicodeError, ValueError, csv.Error) as exc:
        print(f"Error: cannot profile input: {exc}", file=sys.stderr)
        return 2
    try:
        text = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output == "-":
            print(text, end="")
        else:
            pathlib.Path(args.output).write_text(text, encoding="utf-8")
    except (OSError, IsADirectoryError, TypeError, ValueError) as exc:
        print(f"Error: cannot write profile: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
