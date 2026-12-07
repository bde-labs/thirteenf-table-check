import io
import os
import re
import sys
import unittest
from typing import Callable, Dict, List, Optional, Tuple, Union
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True

from thirteenf_table_check import cli, rules  # noqa: E402
from thirteenf_table_check import table as table_module  # noqa: E402
from thirteenf_table_check.table import NS, read_table  # noqa: E402

SAMPLES = os.path.join(ROOT, "samples")


def sample(name: str) -> str:
    return os.path.join(SAMPLES, name)


def read_real(name: str) -> bytes:
    with open(sample(name), "rb") as handle:
        return handle.read()


def prefix_every_element(data: bytes) -> bytes:
    data = data.replace(b'<informationTable xmlns="', b'<informationTable xmlns:ns1="', 1)
    return re.sub(rb"<(/?)([A-Za-z])", rb"<\1ns1:\2", data)


Edit = Union[Tuple[bytes, bytes], Callable[[bytes], bytes]]

# Names that look like sample files but are built in memory from a committed sample (no file is written).
VARIANTS: Dict[str, Tuple[str, List[Edit]]] = {
    "call-zero-voting.xml": ("clean-table.xml", []),
    "bad-discretion.xml": ("clean-table.xml", [(b"<investmentDiscretion>DFND</", b"<investmentDiscretion>DEFINED</")]),
    "lowercase-put.xml": ("clean-table.xml", [(b"<putCall>Call<", b"<putCall>put<"), (b"<Sole>0<", b"<Sole>500<")]),
    "wrong-order.xml": ("clean-table.xml", [(b"<figi>BBG0000EXAM1</figi><value>420000</value>", b"<value>420000</value><figi>BBG0000EXAM1</figi>")]),
    "prefixed.xml": ("clean-table.xml", [prefix_every_element]),
    "wrong-namespace.xml": ("clean-table.xml", [(NS.encode(), b"http://example.com/other")]),
    "voting-over.xml": ("clean-table.xml", [(b"<Shared>500<", b"<Shared>600<")]),
    "voting-under.xml": ("clean-table.xml", [(b"<Shared>500<", b"<Shared>100<")]),
    "other-manager-bad.xml": ("clean-table.xml", [(b"<otherManager>1,2<", b"<otherManager>1,3<")]),
    "one-suspect-table.xml": ("clean-table.xml", [(b"<value>420000<", b"<value>420<")]),
    "wrong-entry-summary.xml": ("clean-summary.xml", [(b"<tableEntryTotal>5<", b"<tableEntryTotal>4<")]),
    "thousands-summary.xml": ("clean-summary.xml", [(b"<tableValueTotal>780000<", b"<tableValueTotal>780<")]),
}


def read_sample(name: str) -> bytes:
    if name not in VARIANTS:
        return read_real(name)
    base, edits = VARIANTS[name]
    data = read_real(base)
    for edit in edits:
        if callable(edit):
            data = edit(data)
        else:
            assert edit[0] in data, edit[0]
            data = data.replace(edit[0], edit[1], 1)
    return data


def read_by_path(path: str) -> bytes:
    return read_sample(os.path.basename(path))


def run(args: List[str], files: Optional[Dict[str, bytes]] = None) -> Tuple[int, str, str]:
    """Run the CLI in-process. `files` maps a fake path to bytes; otherwise real files are read."""
    out, err = io.StringIO(), io.StringIO()
    if files is None:
        code = cli.main(args, out, err, read_by_path)
    else:
        def reader(path: str) -> bytes:
            if path not in files:
                raise FileNotFoundError(path)
            return files[path]
        code = cli.main(args, out, err, reader)
    return code, out.getvalue(), err.getvalue()


def table_xml(rows: List[Dict[str, str]], extra: str = "") -> bytes:
    body = ""
    for r in rows:
        body += (
            "<infoTable><nameOfIssuer>X</nameOfIssuer><titleOfClass>COM</titleOfClass>"
            "<cusip>%(cusip)s</cusip><value>%(value)s</value>"
            "<shrsOrPrnAmt><sshPrnamt>%(shares)s</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>"
            "<investmentDiscretion>SOLE</investmentDiscretion>"
            "<votingAuthority><Sole>%(shares)s</Sole><Shared>0</Shared><None>0</None></votingAuthority></infoTable>"
        ) % r
    return ('<informationTable xmlns="%s">%s%s</informationTable>' % (NS, body, extra)).encode()


def lines(out: str) -> List[str]:
    return out.splitlines()


class CleanAndShape(unittest.TestCase):
    def test_clean_five_row_file_exits_zero(self) -> None:
        code, out, err = run([sample("clean-table.xml"), "--summary", sample("clean-summary.xml"), "--prices", sample("prices.csv")])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(lines(out), ["counts shape=0 totals=0 totals-thousands=0 thousands-suspect=0 thousands-inverted=0 filing-in-thousands=0 voting=0 other-manager=0"])

    def test_bad_investment_discretion_fails_shape(self) -> None:
        code, out, _ = run([sample("bad-discretion.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape row 2: error: investmentDiscretion must be SOLE, DFND or OTR, got 'DEFINED'")

    def test_lowercase_put_fails_shape(self) -> None:
        code, out, _ = run([sample("lowercase-put.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape row 5: error: putCall must be Put or Call, got 'put'")

    def test_out_of_order_element_fails_shape(self) -> None:
        code, out, _ = run([sample("wrong-order.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape row 3: error: element figi is out of order in infoTable")

    def test_prefixed_elements_fail_shape(self) -> None:
        code, out, _ = run([sample("prefixed.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape file: error: prefixed element names are not accepted; use the default namespace")

    def test_wrong_namespace_fails_shape(self) -> None:
        code, out, _ = run([sample("wrong-namespace.xml")])
        self.assertEqual(code, 1)
        self.assertIn("shape file: error: 70 elements are not in the namespace " + NS, lines(out))

    def test_wrong_root_name_fails_shape(self) -> None:
        data = ('<holdings xmlns="%s"></holdings>' % NS).encode()
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape file: error: root element must be informationTable, got holdings")

    def test_sixteen_digit_value_passes_and_seventeen_fails(self) -> None:
        ok = table_xml([dict(cusip="ZZ0000001", value="9999999999999999", shares="1")])
        bad = table_xml([dict(cusip="ZZ0000001", value="10000000000000000", shares="1")])
        self.assertEqual(run(["t.xml"], {"t.xml": ok})[0], 0)
        code, out, _ = run(["t.xml"], {"t.xml": bad})
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape row 1: error: value must be a non-negative integer of 1 to 16 digits, got '10000000000000000'")

    def test_negative_and_decimal_values_fail_shape(self) -> None:
        for text in ("-5", "1.5", "1,000", ""):
            data = table_xml([dict(cusip="ZZ0000001", value=text, shares="1")])
            code, out, _ = run(["t.xml"], {"t.xml": data})
            self.assertEqual(code, 1, text)
            self.assertTrue(lines(out)[0].startswith("shape row 1: error: value must be"), text)

    def test_cusip_and_figi_patterns(self) -> None:
        for cusip in ("ZZ000001", "ZZ00000012", "ZZ00000-1"):
            data = table_xml([dict(cusip=cusip, value="1", shares="1")])
            code, out, _ = run(["t.xml"], {"t.xml": data})
            self.assertEqual(code, 1, cusip)
            self.assertTrue(lines(out)[0].startswith("shape row 1: error: cusip must be 9"), cusip)
        data = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")]).replace(b"<value>", b"<figi>SHORT</figi><value>")
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(lines(out)[0], "shape row 1: error: figi must be 12 letters or digits, got 'SHORT'")

    def test_missing_and_repeated_and_unknown_elements(self) -> None:
        base = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        missing = base.replace(b"<cusip>ZZ0000001</cusip>", b"")
        repeated = base.replace(b"<value>1</value>", b"<value>1</value><value>2</value>")
        unknown = base.replace(b"<value>1</value>", b"<value>1</value><price>3</price>")
        self.assertIn("shape row 1: error: missing element cusip in infoTable", lines(run(["t.xml"], {"t.xml": missing})[1]))
        self.assertIn("shape row 1: error: element value is repeated in infoTable", lines(run(["t.xml"], {"t.xml": repeated})[1]))
        self.assertIn("shape row 1: error: unexpected element price in infoTable", lines(run(["t.xml"], {"t.xml": unknown})[1]))

    def test_share_type_must_be_sh_or_prn(self) -> None:
        data = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")]).replace(b"<sshPrnamtType>SH<", b"<sshPrnamtType>sh<")
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "shape row 1: error: sshPrnamtType must be SH or PRN, got 'sh'")

    def test_other_manager_over_100_characters_fails_shape(self) -> None:
        base = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        long_text = ",".join(["1"] * 51)  # 101 characters
        short_text = ",".join(["1"] * 50)  # 99 characters
        self.assertEqual(len(long_text), 101)
        data = base.replace(b"<votingAuthority>", b"<otherManager>" + long_text.encode() + b"</otherManager><votingAuthority>")
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(lines(out)[0], "shape row 1: error: otherManager is longer than 100 characters")
        data = base.replace(b"<votingAuthority>", b"<otherManager>" + short_text.encode() + b"</otherManager><votingAuthority>")
        rows, findings = read_table(data)
        self.assertEqual(findings, [])
        self.assertEqual(rows[0].other_manager, short_text)

    def test_more_than_the_row_limit_is_a_shape_error(self) -> None:
        one = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        inner = one[one.index(b"<infoTable>"):one.index(b"</informationTable>")]
        data = one[:one.index(b"<infoTable>")] + inner * 4 + b"</informationTable>"
        with mock.patch("thirteenf_table_check.table.MAX_ROWS", 3):
            rows, findings = read_table(data)
        self.assertEqual(len(rows), 4)
        self.assertIn(("shape", None, "error", "more than 3 infoTable rows"), findings)
        self.assertEqual(table_module.MAX_ROWS, 250000)


class Totals(unittest.TestCase):
    def test_summary_with_wrong_entry_total_fails(self) -> None:
        code, out, _ = run([sample("clean-table.xml"), "--summary", sample("wrong-entry-summary.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "totals file: error: tableEntryTotal is 4 but the table has 5 rows")

    def test_summary_value_total_in_thousands_gets_hint(self) -> None:
        code, out, _ = run([sample("clean-table.xml"), "--summary", sample("thousands-summary.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "totals file: error: tableValueTotal is 780 but the rows add up to 780000")
        self.assertEqual(lines(out)[1], "totals-thousands file: note: tableValueTotal is within 1 of the row sum divided by 1,000; the summary may be in thousands")

    def test_wrong_value_total_without_thousands_pattern_has_no_hint(self) -> None:
        summary = read_sample("clean-summary.xml").replace(b"780000", b"700000")
        files = {"t.xml": read_sample("clean-table.xml"), "s.xml": summary}
        code, out, _ = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "totals file: error: tableValueTotal is 700000 but the rows add up to 780000")
        self.assertNotIn("totals-thousands", out.replace("totals-thousands=0", ""))

    def test_thousands_hint_tolerance_is_one(self) -> None:
        rows = [dict(cusip="ZZ0000001", value="780000", shares="1")]
        def summary(total: str) -> bytes:
            return ("<s><tableEntryTotal>1</tableEntryTotal><tableValueTotal>%s</tableValueTotal></s>" % total).encode()
        for total, hint in (("779", True), ("781", True), ("780", True), ("782", False), ("778", False)):
            files = {"t.xml": table_xml(rows), "s.xml": summary(total)}
            _, out, _ = run(["t.xml", "--summary", "s.xml"], files)
            self.assertEqual("totals-thousands file: note" in out, hint, total)

    def test_summary_missing_fields_and_bad_numbers(self) -> None:
        files = {"t.xml": table_xml([dict(cusip="ZZ0000001", value="1", shares="1")]), "s.xml": b"<s></s>"}
        code, out, _ = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual(code, 1)
        self.assertIn("totals file: error: summary has no tableEntryTotal", lines(out))
        self.assertIn("totals file: error: summary has no tableValueTotal", lines(out))
        files["s.xml"] = b"<s><tableEntryTotal>1.0</tableEntryTotal><tableValueTotal>1</tableValueTotal></s>"
        code, out, _ = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual(lines(out)[0], "totals file: error: summary: tableEntryTotal is not a non-negative integer: '1.0'")

    def test_malformed_summary_exits_two(self) -> None:
        files = {"t.xml": table_xml([]), "s.xml": b"<s>"}
        code, out, err = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual((code, out, err), (2, "", "error: summary is not well-formed XML\n"))


class ValueUnits(unittest.TestCase):
    def test_whole_file_in_thousands_gets_filing_in_thousands(self) -> None:
        code, out, _ = run([sample("thousands-table.xml"), "--prices", sample("prices.csv")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "filing-in-thousands file: error: 3 of 3 checked rows have an implied price near 1/1,000 of the reference price; the values look like thousands")
        self.assertNotIn("thousands-suspect row", out)

    def test_single_suspect_row_gets_only_a_row_warning(self) -> None:
        code, out, _ = run([sample("one-suspect-table.xml"), "--prices", sample("prices.csv")])
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "thousands-suspect row 3: warning: implied price is about 1/1,000 of the reference price")
        self.assertNotIn("filing-in-thousands file", out)

    def test_exactly_half_suspect_is_not_a_filing_error(self) -> None:
        prices = "identifier,reference_price\nAAAAAAAA1,10\nAAAAAAAA2,10\n"
        rows = [dict(cusip="AAAAAAAA1", value="10", shares="1000"), dict(cusip="AAAAAAAA2", value="10000", shares="1000")]
        code, out, _ = run(["t.xml", "--prices", "p.csv"], {"t.xml": table_xml(rows), "p.csv": prices.encode()})
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "thousands-suspect row 1: warning: implied price is about 1/1,000 of the reference price")

    def test_band_edges_are_inclusive(self) -> None:
        # reference price 3000 and 333 with 1 share: implied price 1 is ratio 1/3000, implied 111 is exactly 333/3000 ... use ratio checks directly
        prices = {"AAAAAAAA1": rules.Fraction(3000), "AAAAAAAA2": rules.Fraction(333)}
        rows = read_table(table_xml([dict(cusip="AAAAAAAA1", value="1", shares="1"), dict(cusip="AAAAAAAA2", value="1", shares="1")]))[0]
        findings = rules.check_units(rows, prices)
        self.assertEqual([f[0] for f in findings], ["filing-in-thousands"])
        self.assertIn("2 of 2", findings[0][3])
        outside = read_table(table_xml([dict(cusip="AAAAAAAA1", value="1", shares="1")]))[0]
        self.assertEqual(rules.check_units(outside, {"AAAAAAAA1": rules.Fraction(3001)}), [])
        self.assertEqual(rules.check_units(outside, {"AAAAAAAA1": rules.Fraction(332)}), [])

    def test_inverted_band_gets_a_row_warning(self) -> None:
        prices = "identifier,reference_price\nAAAAAAAA1,10\n"
        rows = [dict(cusip="AAAAAAAA1", value="10000000", shares="1000")]
        code, out, _ = run(["t.xml", "--prices", "p.csv"], {"t.xml": table_xml(rows), "p.csv": prices.encode()})
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "thousands-inverted row 1: warning: implied price is about 1000 times the reference price")

    def test_rows_without_a_price_or_with_options_or_prn_are_not_checked(self) -> None:
        prices = "identifier,reference_price\nzz0000001,25.00\nZZ0000004,1\nZZ0000005,24\n"
        files = {"t.xml": read_sample("thousands-table.xml"), "p.csv": prices.encode()}
        code, out, _ = run(["t.xml", "--prices", "p.csv"], files)
        # only row 1 is checked (case-insensitive match): the PRN row and the call row are skipped, rows 2 and 3 have no price
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "filing-in-thousands file: error: 1 of 1 checked rows have an implied price near 1/1,000 of the reference price; the values look like thousands")

    def test_bad_prices_files_exit_two(self) -> None:
        table = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        cases = {
            b"id,price\nZZ0000001,1\n": "prices file must start with the header identifier,reference_price",
            b"identifier,reference_price\nZZ0000001,abc\n": "prices file has a reference_price that is not a number",
            b"identifier,reference_price\nZZ0000001,0\n": "prices file has a reference_price that is not positive",
            b"identifier,reference_price\nZZ0000001\n": "prices file has a row that does not have two fields",
            b"": "prices file must start with the header identifier,reference_price",
        }
        for content, message in cases.items():
            code, out, err = run(["t.xml", "--prices", "p.csv"], {"t.xml": table, "p.csv": content})
            self.assertEqual((code, out, err), (2, "", "error: %s\n" % message), content)

    def test_prices_file_must_be_utf8(self) -> None:
        code, out, err = run(["t.xml", "--prices", "p.csv"], {"t.xml": table_xml([]), "p.csv": b"\xff\xfe"})
        self.assertEqual((code, out, err), (2, "", "error: prices file is not UTF-8\n"))


class Voting(unittest.TestCase):
    def test_voting_over_shares_fails(self) -> None:
        code, out, _ = run([sample("voting-over.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "voting row 2: error: Sole + Shared + None is 2600, more than sshPrnamt 2500")

    def test_voting_under_shares_is_a_note(self) -> None:
        code, out, _ = run([sample("voting-under.xml")])
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "voting row 2: note: Sole + Shared + None is 2100, less than sshPrnamt 2500")

    def test_call_row_with_zero_voting_passes(self) -> None:
        code, out, _ = run([sample("call-zero-voting.xml")])
        self.assertEqual(code, 0)
        self.assertNotIn("voting row", out)

    def test_call_row_with_excess_voting_is_also_exempt(self) -> None:
        data = read_sample("call-zero-voting.xml").replace(b"<Sole>0</Sole>", b"<Sole>999999</Sole>")
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(code, 0)
        self.assertNotIn("voting row", out)

    def test_put_row_is_not_exempt(self) -> None:
        data = read_sample("call-zero-voting.xml").replace(b"<putCall>Call</putCall>", b"<putCall>Put</putCall>")
        code, out, _ = run(["t.xml"], {"t.xml": data})
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "voting row 5: note: Sole + Shared + None is 0, less than sshPrnamt 500")

    def test_sec_sample_voting_row_rebuilt_as_synthetic_fails(self) -> None:
        code, out, _ = run([sample("spec-sample-voting.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "voting row 1: error: Sole + Shared + None is 8482365987415897, more than sshPrnamt 848")


class OtherManager(unittest.TestCase):
    def test_other_manager_missing_from_summary_fails(self) -> None:
        code, out, _ = run([sample("other-manager-bad.xml"), "--summary", sample("clean-summary.xml")])
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[0], "other-manager row 3: error: otherManager 3 is not a sequenceNumber in the summary")

    def test_other_manager_check_is_skipped_without_summary(self) -> None:
        code, out, _ = run([sample("other-manager-bad.xml")])
        self.assertEqual(code, 0)
        self.assertEqual(lines(out)[0], "other-manager file: note: skipped: no --summary given")

    def test_other_manager_entries_must_be_numbers(self) -> None:
        base = table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        data = base.replace(b"<votingAuthority>", b"<otherManager>1,,x</otherManager><votingAuthority>")
        files = {"t.xml": data, "s.xml": read_sample("clean-summary.xml")}
        code, out, _ = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual(code, 1)
        self.assertEqual(lines(out)[2:4], [
            "other-manager row 1: error: otherManager entry '' is not a number",
            "other-manager row 1: error: otherManager entry 'x' is not a number",
        ])


class InputHandling(unittest.TestCase):
    def test_malformed_xml_exits_two(self) -> None:
        code, out, err = run([sample("malformed.xml")])
        self.assertEqual((code, out, err), (2, "", "error: information table is not well-formed XML\n"))

    def test_unknown_encoding_declaration_exits_two(self) -> None:
        data = b'<?xml version="1.0" encoding="UT8-8"?><informationTable/>'
        code, out, err = run(["t.xml"], {"t.xml": data})
        self.assertEqual((code, out, err), (2, "", "error: information table is not well-formed XML\n"))

    def test_missing_file_exits_two(self) -> None:
        code, out, err = run([sample("does-not-exist.xml")])
        self.assertEqual((code, out, err), (2, "", "error: cannot read an input file\n"))

    def test_doctype_and_entities_are_refused(self) -> None:
        data = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><informationTable>&a;</informationTable>'
        code, out, err = run(["t.xml"], {"t.xml": data})
        self.assertEqual((code, out, err), (2, "", "error: information table has a DTD or entity declaration, which is not allowed\n"))

    def test_input_over_the_size_limit_is_refused(self) -> None:
        data = b"<informationTable>" + b" " * 2000 + b"</informationTable>"
        with mock.patch("thirteenf_table_check.table.MAX_BYTES", 1000):
            code, out, err = run(["t.xml"], {"t.xml": data})
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: information table is larger than 1000 bytes\n")
        self.assertEqual(table_module.MAX_BYTES, 128 * 1024 * 1024)

    def test_bad_arguments_print_usage_and_exit_two(self) -> None:
        usage = "usage: thirteenf_table_check INFOTABLE [--summary FILE] [--prices FILE]\n"
        for args in ([], ["a.xml", "b.xml"], ["a.xml", "--summary"], ["--bogus", "a.xml"], ["a.xml", "--prices", "p", "--prices", "q"]):
            self.assertEqual(run(args, {}), (2, "", usage), args)

    def test_empty_table_has_no_rows_and_exits_zero(self) -> None:
        code, out, _ = run(["t.xml"], {"t.xml": table_xml([])})
        self.assertEqual(code, 0)

    def test_utf8_declaration_and_bom_are_accepted(self) -> None:
        data = b"\xef\xbb\xbf" + table_xml([dict(cusip="ZZ0000001", value="1", shares="1")])
        self.assertEqual(run(["t.xml"], {"t.xml": data})[0], 0)

    def test_findings_are_sorted_by_check_then_row(self) -> None:
        files = {
            "t.xml": read_sample("voting-over.xml").replace(b"DFND", b"BAD", 1),
            "s.xml": read_sample("wrong-entry-summary.xml"),
        }
        code, out, _ = run(["t.xml", "--summary", "s.xml"], files)
        self.assertEqual([l.split(" ")[0] for l in lines(out)[:-1]], ["shape", "totals", "voting"])

    def test_counts_line_is_last_and_lists_every_check(self) -> None:
        _, out, _ = run([sample("clean-table.xml")])
        names = [part.split("=")[0] for part in lines(out)[-1].split(" ")[1:]]
        self.assertEqual(names, list(cli.CHECK_IDS))


if __name__ == "__main__":
    unittest.main()
