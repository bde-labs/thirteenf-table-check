"""Command line: python3 -B -m thirteenf_table_check INFOTABLE [--summary FILE] [--prices FILE]."""

import sys
from typing import Callable, Dict, List, Optional, TextIO, Tuple

from . import rules
from .table import Finding, Findings, InputError, read_table

CHECK_IDS = (
    "shape", "totals", "totals-thousands", "thousands-suspect",
    "thousands-inverted", "filing-in-thousands", "voting", "other-manager",
)
USAGE = "usage: thirteenf_table_check INFOTABLE [--summary FILE] [--prices FILE]"


def read_file(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def parse_args(argv: List[str]) -> Optional[Tuple[str, Optional[str], Optional[str]]]:
    table: Optional[str] = None
    options: Dict[str, str] = {}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--summary", "--prices"):
            if i + 1 >= len(argv) or arg in options:
                return None
            options[arg] = argv[i + 1]
            i += 2
        elif arg.startswith("-") or table is not None:
            return None
        else:
            table = arg
            i += 1
    if table is None:
        return None
    return table, options.get("--summary"), options.get("--prices")


def lint(table_bytes: bytes, summary_bytes: Optional[bytes] = None, prices_text: Optional[str] = None) -> Findings:
    """Return the sorted list of findings (check id, row or None, severity, message)."""
    rows, findings = read_table(table_bytes)
    summary = None
    if summary_bytes is not None:
        summary = rules.read_summary(summary_bytes)
        findings += rules.check_totals(rows, summary)
    if prices_text is not None:
        findings += rules.check_units(rows, rules.read_prices(prices_text))
    findings += rules.check_voting(rows)
    findings += rules.check_other_managers(rows, summary)
    order = {name: i for i, name in enumerate(CHECK_IDS)}
    return sorted(findings, key=lambda f: (order[f[0]], f[1] or 0))


def format_finding(finding: Finding) -> str:
    check, row, severity, message = finding
    where = "file" if row is None else "row %d" % row
    return "%s %s: %s: %s" % (check, where, severity, message)


def main(argv: List[str], out: Optional[TextIO] = None, err: Optional[TextIO] = None, reader: Callable[[str], bytes] = read_file) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    parsed = parse_args(argv)
    if parsed is None:
        err.write(USAGE + "\n")
        return 2
    table_path, summary_path, prices_path = parsed
    try:
        try:
            table_bytes = reader(table_path)
            summary_bytes = reader(summary_path) if summary_path else None
            prices_bytes = reader(prices_path) if prices_path else None
        except OSError:
            raise InputError("cannot read an input file")
        prices_text = None
        if prices_bytes is not None:
            try:
                prices_text = prices_bytes.decode("utf-8")
            except UnicodeDecodeError:
                raise InputError("prices file is not UTF-8")
        findings = lint(table_bytes, summary_bytes, prices_text)
    except InputError as exc:
        err.write("error: %s\n" % exc)
        return 2
    for finding in findings:
        out.write(format_finding(finding) + "\n")
    counts: Dict[str, int] = {name: 0 for name in CHECK_IDS}
    for finding in findings:
        counts[finding[0]] += 1
    out.write("counts " + " ".join("%s=%d" % (name, counts[name]) for name in CHECK_IDS) + "\n")
    errors = sum(1 for f in findings if f[2] == "error")
    return 1 if errors else 0


def main_cli() -> int:
    """Console-script entry point: run main() on the process arguments."""
    return main(sys.argv[1:])
