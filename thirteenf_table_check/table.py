"""Read an information table and check its shape (check id: shape)."""

import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple, Union

NS = "http://www.sec.gov/edgar/document/thirteenf/informationtable"
MAX_BYTES = 128 * 1024 * 1024
MAX_ROWS = 250000

ROW_ORDER = (
    "nameOfIssuer", "titleOfClass", "cusip", "figi", "value", "shrsOrPrnAmt",
    "putCall", "investmentDiscretion", "otherManager", "votingAuthority",
)
ROW_REQUIRED = (
    "nameOfIssuer", "titleOfClass", "cusip", "value", "shrsOrPrnAmt",
    "investmentDiscretion", "votingAuthority",
)
AMOUNT_ORDER = ("sshPrnamt", "sshPrnamtType")
VOTING_ORDER = ("Sole", "Shared", "None")

CUSIP_RE = re.compile(r"[A-Za-z0-9]{9}")
FIGI_RE = re.compile(r"[A-Za-z0-9]{12}")
INT_RE = re.compile(r"[0-9]{1,16}")
PREFIXED_RE = re.compile(r"<[A-Za-z_][\w.-]*:[\w.-]+")
COMMENT_RE = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>", re.S)


Finding = Tuple[str, Optional[int], str, str]
Findings = List[Finding]
Element = ET.Element


class InputError(Exception):
    """The input cannot be read as XML (exit code 2)."""


class Row:
    """One infoTable row after shape checking. Fields are None when missing or invalid."""

    def __init__(self, number: int) -> None:
        self.number = number
        self.cusip: Optional[str] = None
        self.value: Optional[int] = None
        self.shares: Optional[int] = None
        self.share_type: Optional[str] = None
        self.put_call: Optional[str] = None
        self.put_call_raw: Optional[str] = None
        self.other_manager: Optional[str] = None
        self.sole: Optional[int] = None
        self.shared: Optional[int] = None
        self.none: Optional[int] = None


def parse_xml(data: bytes, role: str) -> Element:
    """Parse bytes, refusing DTDs and entity declarations. Return the root element."""
    if len(data) > MAX_BYTES:
        raise InputError("%s is larger than %d bytes" % (role, MAX_BYTES))
    head = data.decode("latin-1")
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise InputError("%s has a DTD or entity declaration, which is not allowed" % role)
    try:
        return ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        raise InputError("%s is not well-formed XML" % role)


def has_prefixed_elements(data: bytes) -> bool:
    text = COMMENT_RE.sub("", data.decode("latin-1"))
    return PREFIXED_RE.search(text) is not None


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def qualified(tag: str) -> bool:
    return tag.startswith("{" + NS + "}")


def walk_sequence(parent: Element, order: Tuple[str, ...], required: Tuple[str, ...], rownum: Optional[int], findings: Findings, label: str) -> Dict[str, Element]:
    """Check that children follow `order`, once each, with `required` present.

    Returns {local name: element} for the children that were acceptable.
    """
    found: Dict[str, Element] = {}
    pos = -1
    for child in parent:
        name = local(child.tag)
        if name not in order:
            findings.append(("shape", rownum, "error", "unexpected element %s in %s" % (name, label)))
            continue
        idx = order.index(name)
        if name in found:
            findings.append(("shape", rownum, "error", "element %s is repeated in %s" % (name, label)))
            continue
        if idx < pos:
            findings.append(("shape", rownum, "error", "element %s is out of order in %s" % (name, label)))
        else:
            pos = idx
        found[name] = child
    for name in required:
        if name not in found:
            findings.append(("shape", rownum, "error", "missing element %s in %s" % (name, label)))
    return found


def text_of(element: Element) -> str:
    return (element.text or "").strip()


def int_field(element: Element, name: str, rownum: int, findings: Findings) -> Optional[int]:
    value = text_of(element)
    if not INT_RE.fullmatch(value):
        findings.append(("shape", rownum, "error", "%s must be a non-negative integer of 1 to 16 digits, got %r" % (name, value)))
        return None
    return int(value)


def read_table(data: bytes) -> Tuple[List[Row], Findings]:
    """Return (rows, findings) for the information-table bytes."""
    root = parse_xml(data, "information table")
    findings: Findings = []
    if local(root.tag) != "informationTable":
        findings.append(("shape", None, "error", "root element must be informationTable, got %s" % local(root.tag)))
    outside = sum(1 for e in root.iter() if not qualified(e.tag))
    if outside:
        findings.append(("shape", None, "error", "%d elements are not in the namespace %s" % (outside, NS)))
    if has_prefixed_elements(data):
        findings.append(("shape", None, "error", "prefixed element names are not accepted; use the default namespace"))
    tables = [c for c in root if local(c.tag) == "infoTable"]
    for child in root:
        if local(child.tag) != "infoTable":
            findings.append(("shape", None, "error", "unexpected element %s directly under the root" % local(child.tag)))
    if len(tables) > MAX_ROWS:
        findings.append(("shape", None, "error", "more than %d infoTable rows" % MAX_ROWS))
    rows: List[Row] = []
    for number, table in enumerate(tables, 1):
        rows.append(read_row(table, number, findings))
    return rows, findings


def read_row(table: Element, number: int, findings: Findings) -> Row:
    row = Row(number)
    found = walk_sequence(table, ROW_ORDER, ROW_REQUIRED, number, findings, "infoTable")
    for name in ("nameOfIssuer", "titleOfClass"):
        if name in found and not text_of(found[name]):
            findings.append(("shape", number, "error", "%s is empty" % name))
    if "cusip" in found:
        value = text_of(found["cusip"])
        if CUSIP_RE.fullmatch(value):
            row.cusip = value
        else:
            findings.append(("shape", number, "error", "cusip must be 9 letters or digits, got %r" % value))
    if "figi" in found:
        value = text_of(found["figi"])
        if not FIGI_RE.fullmatch(value):
            findings.append(("shape", number, "error", "figi must be 12 letters or digits, got %r" % value))
    if "value" in found:
        row.value = int_field(found["value"], "value", number, findings)
    if "putCall" in found:
        value = text_of(found["putCall"])
        row.put_call_raw = value
        if value in ("Put", "Call"):
            row.put_call = value
        else:
            findings.append(("shape", number, "error", "putCall must be Put or Call, got %r" % value))
    if "investmentDiscretion" in found:
        value = text_of(found["investmentDiscretion"])
        if value not in ("SOLE", "DFND", "OTR"):
            findings.append(("shape", number, "error", "investmentDiscretion must be SOLE, DFND or OTR, got %r" % value))
    if "otherManager" in found:
        value = text_of(found["otherManager"])
        if len(value) > 100:
            findings.append(("shape", number, "error", "otherManager is longer than 100 characters"))
        else:
            row.other_manager = value
    if "shrsOrPrnAmt" in found:
        amount = walk_sequence(found["shrsOrPrnAmt"], AMOUNT_ORDER, AMOUNT_ORDER, number, findings, "shrsOrPrnAmt")
        if "sshPrnamt" in amount:
            row.shares = int_field(amount["sshPrnamt"], "sshPrnamt", number, findings)
        if "sshPrnamtType" in amount:
            value = text_of(amount["sshPrnamtType"])
            if value in ("SH", "PRN"):
                row.share_type = value
            else:
                findings.append(("shape", number, "error", "sshPrnamtType must be SH or PRN, got %r" % value))
    if "votingAuthority" in found:
        voting = walk_sequence(found["votingAuthority"], VOTING_ORDER, VOTING_ORDER, number, findings, "votingAuthority")
        for name, attr in (("Sole", "sole"), ("Shared", "shared"), ("None", "none")):
            if name in voting:
                setattr(row, attr, int_field(voting[name], name, number, findings))
    return row
