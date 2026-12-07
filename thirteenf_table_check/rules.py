"""The arithmetic checks: totals, value units, voting, other managers."""

import csv
import io
from fractions import Fraction
from typing import Dict, List, Optional, Set

from .table import Finding, Findings, InputError, Row, local, parse_xml

LOW = Fraction(1, 3000)
HIGH = Fraction(1, 333)
INV_LOW = Fraction(333)
INV_HIGH = Fraction(3000)


class Summary:
    def __init__(self) -> None:
        self.entry_total: Optional[int] = None
        self.value_total: Optional[int] = None
        self.sequence_numbers: Set[int] = set()
        self.problems: List[str] = []


def read_summary(data: bytes) -> Summary:
    """Find the three fields by element name anywhere in the fragment (any namespace)."""
    root = parse_xml(data, "summary")
    summary = Summary()
    for element in root.iter():
        name = local(element.tag)
        text = (element.text or "").strip()
        if name in ("tableEntryTotal", "tableValueTotal"):
            if text.isascii() and text.isdigit():
                if name == "tableEntryTotal":
                    summary.entry_total = int(text)
                else:
                    summary.value_total = int(text)
            else:
                summary.problems.append("%s is not a non-negative integer: %r" % (name, text))
        elif name == "sequenceNumber":
            if text.isascii() and text.isdigit():
                summary.sequence_numbers.add(int(text))
            else:
                summary.problems.append("sequenceNumber is not a non-negative integer: %r" % text)
    return summary


def check_totals(rows: List[Row], summary: Summary) -> Findings:
    findings: Findings = []
    for problem in summary.problems:
        findings.append(("totals", None, "error", "summary: " + problem))
    if summary.entry_total is None and not any("tableEntryTotal" in p for p in summary.problems):
        findings.append(("totals", None, "error", "summary has no tableEntryTotal"))
    if summary.value_total is None and not any("tableValueTotal" in p for p in summary.problems):
        findings.append(("totals", None, "error", "summary has no tableValueTotal"))
    if summary.entry_total is not None and summary.entry_total != len(rows):
        findings.append(("totals", None, "error", "tableEntryTotal is %d but the table has %d rows" % (summary.entry_total, len(rows))))
    if summary.value_total is not None:
        total = sum(r.value for r in rows if r.value is not None)
        if summary.value_total != total:
            findings.append(("totals", None, "error", "tableValueTotal is %d but the rows add up to %d" % (summary.value_total, total)))
            if abs(summary.value_total - Fraction(total, 1000)) <= 1:
                findings.append(("totals-thousands", None, "note", "tableValueTotal is within 1 of the row sum divided by 1,000; the summary may be in thousands"))
    return findings


def read_prices(text: str) -> Dict[str, Fraction]:
    """Return {identifier: Fraction}. Raise InputError for a bad file."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header is None or [h.strip() for h in header] != ["identifier", "reference_price"]:
        raise InputError("prices file must start with the header identifier,reference_price")
    prices: Dict[str, Fraction] = {}
    for line in reader:
        if not line:
            continue
        if len(line) != 2:
            raise InputError("prices file has a row that does not have two fields")
        try:
            price = Fraction(line[1].strip())
        except (ValueError, ZeroDivisionError):
            raise InputError("prices file has a reference_price that is not a number")
        if price <= 0:
            raise InputError("prices file has a reference_price that is not positive")
        prices[line[0].strip().upper()] = price
    return prices


def check_units(rows: List[Row], prices: Dict[str, Fraction]) -> Findings:
    findings: Findings = []
    checked = 0
    suspect: List[Row] = []
    for row in rows:
        if row.share_type != "SH" or row.put_call_raw is not None:
            continue
        if row.cusip is None or row.value is None or not row.shares:
            continue
        reference = prices.get(row.cusip.upper())
        if reference is None:
            continue
        checked += 1
        ratio = Fraction(row.value, row.shares) / reference
        if LOW <= ratio <= HIGH:
            suspect.append(row)
        elif INV_LOW <= ratio <= INV_HIGH:
            findings.append(("thousands-inverted", row.number, "warning", "implied price is about %d times the reference price" % round(ratio)))
    if checked and len(suspect) * 2 > checked:
        findings.append(("filing-in-thousands", None, "error", "%d of %d checked rows have an implied price near 1/1,000 of the reference price; the values look like thousands" % (len(suspect), checked)))
    else:
        for row in suspect:
            findings.append(("thousands-suspect", row.number, "warning", "implied price is about 1/1,000 of the reference price"))
    return findings


def check_voting(rows: List[Row]) -> Findings:
    findings: Findings = []
    for row in rows:
        if (row.put_call_raw or "").lower() == "call":
            continue
        if None in (row.sole, row.shared, row.none, row.shares):
            continue
        total = row.sole + row.shared + row.none
        if total > row.shares:
            findings.append(("voting", row.number, "error", "Sole + Shared + None is %d, more than sshPrnamt %d" % (total, row.shares)))
        elif total < row.shares:
            findings.append(("voting", row.number, "note", "Sole + Shared + None is %d, less than sshPrnamt %d" % (total, row.shares)))
    return findings


def check_other_managers(rows: List[Row], summary: Optional[Summary]) -> Findings:
    if summary is None:
        return [("other-manager", None, "note", "skipped: no --summary given")]
    findings: Findings = []
    for row in rows:
        if row.other_manager is None:
            continue
        for token in row.other_manager.split(","):
            token = token.strip()
            if not (token.isascii() and token.isdigit()):
                findings.append(("other-manager", row.number, "error", "otherManager entry %r is not a number" % token))
            elif int(token) not in summary.sequence_numbers:
                findings.append(("other-manager", row.number, "error", "otherManager %s is not a sequenceNumber in the summary" % token))
    return findings
