# thirteenf-table-check

Catch structure errors, wrong summary totals and values filed in thousands in made-up SEC Form 13F information tables, offline.

[![Checks](https://github.com/bde-labs/thirteenf-table-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/thirteenf-table-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/thirteenf-table-check thirteenf-table-check INFOTABLE.xml --prices PRICES.csv

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/thirteenf-table-check
thirteenf-table-check INFOTABLE.xml --prices PRICES.csv

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/thirteenf-table-check.git && cd thirteenf-table-check
python3 -B -m thirteenf_table_check samples/clean-table.xml --summary samples/clean-summary.xml --prices samples/prices.csv
python3 -B -m thirteenf_table_check samples/thousands-table.xml --prices samples/prices.csv
bash check
```

Output of `python3 -B -m thirteenf_table_check samples/thousands-table.xml --prices samples/prices.csv` (exit code 1):

```text
filing-in-thousands file: error: 3 of 3 checked rows have an implied price near 1/1,000 of the reference price; the values look like thousands
other-manager file: note: skipped: no --summary given
counts shape=0 totals=0 totals-thousands=0 thousands-suspect=0 thousands-inverted=0 filing-in-thousands=1 voting=0 other-manager=1
```

An offline lint for one **made-up** SEC Form 13F information-table XML file. It checks the structure against the public EDGAR v2.0 rules (without an XSD engine) and runs four arithmetic sanity checks: summary totals, thousands-versus-dollars values, voting-authority sums and other-manager numbers.

This is a structure and arithmetic lint for data engineering. It is **not** investment advice and **not** a filing tool, and EDGAR acceptance is the only authority on a real filing. The sample files use invented issuer names, made-up 9-character identifiers and invented prices. No real holdings, no real CUSIPs and no network are involved. The tool only reads files and never writes one.

## Run

```
python3 -B -m thirteenf_table_check INFOTABLE.xml [--summary SUMMARY.xml] [--prices PRICES.csv]
bash check
```

Standard library only, Python 3.9 or newer, run from this folder. Use `python3 -B` so no `__pycache__` folder appears.

- `INFOTABLE.xml`: the information table (root `informationTable`).
- `--summary`: a small fragment holding `tableEntryTotal`, `tableValueTotal` and `otherManagers2Info/otherManager2/sequenceNumber`. The elements are found by name in any namespace.
- `--prices`: a CSV with the header `identifier,reference_price`. The identifier is matched to the row's `cusip`, ignoring case.

Output is one line per finding, `<check-id> row <n>: <severity>: <message>` (or `file` instead of `row <n>`), then one `counts` line with every check id. Exit 1 if any finding is an `error`, 0 otherwise (warnings and notes never fail), 2 for unusable input (one `error:` line on stderr, empty stdout).

## Checks

| Check id | Severity | What it reports |
|---|---|---|
| `shape` | error | Root is not `informationTable`; elements outside namespace `http://www.sec.gov/edgar/document/thirteenf/informationtable`; prefixed element names; child order, missing, repeated or unknown elements; `cusip` not 9 letters or digits; `figi` not 12; `value`, `sshPrnamt`, `Sole`, `Shared`, `None` not an integer of 1 to 16 digits; `sshPrnamtType` not `SH` or `PRN`; `putCall` not `Put` or `Call` (case-sensitive); `investmentDiscretion` not `SOLE`, `DFND` or `OTR`; `otherManager` over 100 characters; more than 250,000 rows. |
| `totals` | error | With `--summary`: `tableEntryTotal` differs from the row count, or `tableValueTotal` differs from the sum of `value` (staff FAQ 35 and 36). |
| `totals-thousands` | note | The wrong `tableValueTotal` is within 1 of the row sum divided by 1,000. |
| `thousands-suspect` | warning | With `--prices`: a share row (`SH`, no `putCall`) whose implied price (`value` / `sshPrnamt`) is between 1/3,000 and 1/333 of the reference price. |
| `thousands-inverted` | warning | The implied price is between 333 and 3,000 times the reference price. |
| `filing-in-thousands` | error | More than half of the checked rows are `thousands-suspect`. One error replaces the row warnings (Special Instruction 8: values are whole dollars since January 3, 2023). |
| `voting` | error or note | `Sole + Shared + None` above `sshPrnamt` is an error; below it is a note, because the form does not require equality. Rows with `putCall` `Call` are exempt (Special Instruction 10). |
| `other-manager` | error or note | With `--summary`: every number in a comma-separated `otherManager` must be a `sequenceNumber` in the summary (FAQ 48). Without `--summary` one note says the check was skipped. |

## What this is not

- The 1/3,000 to 1/333 and 333 to 3,000 bands, and the "more than half" rule, are **this project's heuristic**, not an SEC rule. Reference prices are your own input and may differ from the real price on the filing date.
- Equality of the voting numbers with the share count is a common data-quality expectation, not a stated rule, so a shortfall is only a note.
- The checks are a subset of the real rules. The XSD files are not vendored, the cover page, 13F-NT, 13F-CTR, confidential treatment, the Official List of 13(f) securities, CUSIP check digits, FIGI validity beyond the pattern and de minimis omissions are out of scope.
- It does not know whether EDGAR warns about sub-dollar implied prices (open fact).
- Inputs with a DTD or entity declaration are refused, and so is an input over 128 MiB.

## Sources

EDGAR Form 13F XML Technical Specification v2.0; Form 13F instructions (Special Instructions 8, 10 and 11.b.viii); the SEC staff FAQ on Form 13F (35, 36, 43, 48, 50a, 62); adopting release 34-95148. They are US government works and are described here, not copied.

## Contributing

Bug reports and ideas are welcome. Open an issue at https://github.com/bde-labs/thirteenf-table-check/issues or start a thread at https://github.com/bde-labs/thirteenf-table-check/discussions. Run `bash check` before you send a pull request.
