#!/usr/bin/env python3
"""Compare two CSV/TSV datasets by shape, key uniqueness, and aggregates."""
import argparse
import csv
import hashlib
import io
import json
import math
import pathlib
import sys
from collections import Counter


def read(path, delimiter=None):
    source = pathlib.Path(path)
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    sample = text[:8192]
    if delimiter is not None:
        if len(delimiter) != 1:
            raise ValueError("--delimiter must be a single character")
        selected = delimiter
    else:
        try:
            selected = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error:
            selected = ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=selected)
    fieldnames = list(reader.fieldnames or [])
    dup_headers = sorted({h for h in fieldnames if fieldnames.count(h) > 1})
    if dup_headers:
        raise ValueError(f"duplicate CSV column header(s): {', '.join(repr(h) for h in dup_headers)}")
    rows = list(reader)
    return rows, fieldnames, digest


def main():
    parser = argparse.ArgumentParser(description="Reconcile two delimited datasets without modifying them.")
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--key", action="append", required=True)
    parser.add_argument("--sum", dest="sums", action="append", default=[])
    parser.add_argument("--delimiter")
    parser.add_argument("--output", default="-")
    args = parser.parse_args()
    if args.delimiter is not None and len(args.delimiter) != 1:
        parser.error("--delimiter must be a single character")
    try:
        before_path = pathlib.Path(args.before).resolve(strict=True)
        after_path = pathlib.Path(args.after).resolve(strict=True)
        before, before_fields, before_hash = read(before_path, args.delimiter)
        after, after_fields, after_hash = read(after_path, args.delimiter)
        if args.output != "-":
            output_path = pathlib.Path(args.output).resolve()
            if output_path.exists() and (output_path.samefile(before_path) or output_path.samefile(after_path)):
                print("Error: --output must not overwrite or alias an input", file=sys.stderr)
                return 2
    except (OSError, UnicodeError, ValueError, csv.Error) as exc:
        print(f"Error: cannot read dataset: {exc}", file=sys.stderr)
        return 2

    required_cols = list(dict.fromkeys(list(args.key) + list(args.sums)))
    missing_before = [col for col in required_cols if col not in before_fields]
    missing_after = [col for col in required_cols if col not in after_fields]
    if missing_before or missing_after:
        parts = []
        if missing_before:
            parts.append(f"before missing {missing_before}")
        if missing_after:
            parts.append(f"after missing {missing_after}")
        print(f"Error: requested column(s) not found ({'; '.join(parts)})", file=sys.stderr)
        return 2

    def keys(rows):
        return [tuple(row.get(key) for key in args.key) for row in rows]

    before_keys, after_keys = keys(before), keys(after)
    result = {
        "before": {"rows": len(before), "sha256": before_hash, "duplicate_keys": sum(n - 1 for n in Counter(before_keys).values() if n > 1)},
        "after": {"rows": len(after), "sha256": after_hash, "duplicate_keys": sum(n - 1 for n in Counter(after_keys).values() if n > 1)},
        "key": args.key,
        "missing_keys": len(set(before_keys) - set(after_keys)),
        "new_keys": len(set(after_keys) - set(before_keys)),
        "sums": {},
    }
    for column in args.sums:
        def total(rows):
            values = [float(row[column]) for row in rows if row.get(column) not in (None, "")]
            if any(not math.isfinite(value) for value in values):
                raise ValueError("non-finite numeric value")
            total_val = sum(values)
            if not math.isfinite(total_val):
                raise ValueError("sum overflowed to non-finite value")
            return total_val
        try:
            before_total, after_total = total(before), total(after)
            delta = after_total - before_total
            if not math.isfinite(delta):
                raise ValueError("delta overflowed to non-finite value")
        except (KeyError, TypeError, ValueError) as exc:
            print(f"Error: cannot sum {column}: {exc}", file=sys.stderr)
            return 2
        result["sums"][column] = {"before": before_total, "after": after_total, "delta": delta}
    try:
        text = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output == "-":
            print(text, end="")
        else:
            pathlib.Path(args.output).write_text(text, encoding="utf-8")
    except (OSError, IsADirectoryError, TypeError, ValueError) as exc:
        print(f"Error: cannot write reconciliation: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
