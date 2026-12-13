"""Generate the SYNTHETIC SEC response fixtures used by the offline test suite.

Every file written here is synthetic: the companies, CIKs (999000000x), tickers, accession
numbers and amounts are invented. Only the JSON *structure* follows the official SEC EDGAR
responses documented at https://www.sec.gov/edgar/sec-api-documentation (submissions,
companyfacts, company_tickers_exchange). No file is a copy of a real SEC response and none
may be presented as company data.

Regenerate after editing (from backend/):

    uv run python tests/fixtures/sec/generate_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
NOTICE = (
    "SYNTHETIC TEST FIXTURE. Structure follows SEC EDGAR JSON; every company, identifier and "
    "value is invented for offline tests. Not real company data."
)

DEVICES = "9990000001"
INDUSTRIAL = "9990000002"
SHELL = "9990000003"


def accn(cik: str, year: int, seq: int) -> str:
    return f"{cik}-{year % 100:02d}-{seq:06d}"


# --------------------------------------------------------------------------- company 1
# Fixture Devices Inc.: September 52/53-week fiscal year (fiscalYearEnd 0928), 10-Qs with
# year-to-date cash flows, a 10-K/A restating FY2024 revenue, an exact duplicate fact, an
# unmapped concept, an excluded concept and a non-standard unit. Its FY2024 balance sheet
# has every input of the Phase 3 ratios except short-term investments (deliberately absent).

D_10K_23 = accn(DEVICES, 2023, 10)
D_10Q1_24 = accn(DEVICES, 2024, 2)
D_10Q2_24 = accn(DEVICES, 2024, 5)
D_10Q3_24 = accn(DEVICES, 2024, 8)
D_8K_24 = accn(DEVICES, 2024, 11)
D_10K_24 = accn(DEVICES, 2024, 12)
D_10KA_24 = accn(DEVICES, 2025, 1)

D_FILINGS = {
    D_10K_23: ("10-K", 2023, "FY", "2023-11-03", "2023-09-30"),
    D_10Q1_24: ("10-Q", 2024, "Q1", "2024-02-02", "2023-12-30"),
    D_10Q2_24: ("10-Q", 2024, "Q2", "2024-05-03", "2024-03-30"),
    D_10Q3_24: ("10-Q", 2024, "Q3", "2024-08-02", "2024-06-29"),
    D_10K_24: ("10-K", 2024, "FY", "2024-11-01", "2024-09-28"),
    D_10KA_24: ("10-K/A", 2024, "FY", "2025-01-15", "2024-09-28"),
}

FY23 = ("2022-10-02", "2023-09-30")
FY24 = ("2023-10-01", "2024-09-28")
Q1 = ("2023-10-01", "2023-12-30")
H1 = ("2023-10-01", "2024-03-30")
M9 = ("2023-10-01", "2024-06-29")
Q2 = ("2023-12-31", "2024-03-30")
Q3 = ("2024-03-31", "2024-06-29")


def fact(
    filings: dict[str, tuple[str, int, str, str, str]],
    accession: str,
    value: Any,
    period: tuple[str, str] | str,
    frame: str | None = None,
) -> dict[str, Any]:
    form, fy, fp, filed, _ = filings[accession]
    item: dict[str, Any] = {}
    if isinstance(period, tuple):
        item["start"], item["end"] = period
    else:
        item["end"] = period
    item.update({"val": value, "accn": accession, "fy": fy, "fp": fp, "form": form, "filed": filed})
    if frame:
        item["frame"] = frame
    return item


def concept(label: str, units: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return {"label": label, "description": f"Synthetic description for {label}.", "units": units}


def devices_facts() -> dict[str, Any]:
    f = D_FILINGS

    def usd(*items: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        return {"USD": list(items)}

    us_gaap = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
            "Revenue from Contract with Customer, Excluding Assessed Tax",
            usd(
                fact(f, D_10K_23, 400000000, FY23),
                fact(f, D_10K_24, 400000000, FY23, "CY2023"),
                fact(f, D_10Q1_24, 110000000, Q1, "CY2023Q4"),
                fact(f, D_10Q2_24, 95000000, Q2, "CY2024Q1"),
                fact(f, D_10Q2_24, 205000000, H1),
                fact(f, D_10Q3_24, 100000000, Q3, "CY2024Q2"),
                fact(f, D_10Q3_24, 305000000, M9),
                fact(f, D_10K_24, 420000000, FY24),
                fact(f, D_10KA_24, 421500000, FY24, "CY2024"),
            ),
        ),
        "CostOfGoodsAndServicesSold": concept(
            "Cost of Goods and Services Sold",
            usd(
                fact(f, D_10K_23, 240000000, FY23),
                fact(f, D_10Q3_24, 180000000, M9),
                fact(f, D_10K_24, 250000000, FY24),
            ),
        ),
        "GrossProfit": concept("Gross Profit", usd(fact(f, D_10K_24, 170000000, FY24))),
        "NetIncomeLoss": concept(
            "Net Income (Loss) Attributable to Parent",
            usd(
                fact(f, D_10K_23, -15000000, FY23),
                fact(f, D_10Q1_24, 10000000, Q1),
                fact(f, D_10K_24, 30000000, FY24),
            ),
        ),
        "EarningsPerShareDiluted": concept(
            "Earnings Per Share, Diluted",
            {
                "USD/shares": [
                    fact(f, D_10K_23, -0.76, FY23),
                    fact(f, D_10Q1_24, 0.50, Q1),
                    fact(f, D_10Q2_24, 1.05, H1),
                    fact(f, D_10K_24, 1.50, FY24),
                ]
            },
        ),
        "EarningsPerShareBasic": concept(
            "Earnings Per Share, Basic",
            {"USD/shares": [fact(f, D_10K_24, 1.52, FY24)]},
        ),
        "NetCashProvidedByUsedInOperatingActivities": concept(
            "Net Cash Provided by (Used in) Operating Activities",
            usd(
                fact(f, D_10Q1_24, 25000000, Q1),
                fact(f, D_10Q2_24, 60000000, H1),
                fact(f, D_10Q3_24, 90000000, M9),
                fact(f, D_10K_24, 130000000, FY24),
            ),
        ),
        "PaymentsToAcquirePropertyPlantAndEquipment": concept(
            "Payments to Acquire Property, Plant, and Equipment",
            usd(
                fact(f, D_10Q1_24, 5000000, Q1),
                fact(f, D_10Q2_24, 11000000, H1),
                fact(f, D_10Q3_24, 16000000, M9),
                fact(f, D_10K_24, 22000000, FY24),
            ),
        ),
        "Assets": concept(
            "Assets",
            usd(
                fact(f, D_10K_23, 900000000, FY23[1]),
                fact(f, D_10K_24, 900000000, FY23[1], "CY2023Q3I"),
                fact(f, D_10K_24, 950000000, FY24[1], "CY2024Q3I"),
                # Exact duplicate of the previous fact (same filing, period and value).
                fact(f, D_10K_24, 950000000, FY24[1]),
            ),
        ),
        "AssetsCurrent": concept("Assets, Current", usd(fact(f, D_10K_24, 300000000, FY24[1]))),
        "LiabilitiesCurrent": concept(
            "Liabilities, Current", usd(fact(f, D_10K_24, 200000000, FY24[1]))
        ),
        "Liabilities": concept("Liabilities", usd(fact(f, D_10K_24, 600000000, FY24[1]))),
        "StockholdersEquity": concept(
            "Stockholders' Equity Attributable to Parent",
            usd(
                fact(f, D_10K_23, 330000000, FY23[1]),
                fact(f, D_10K_24, 350000000, FY24[1]),
            ),
        ),
        "CashAndCashEquivalentsAtCarryingValue": concept(
            "Cash and Cash Equivalents, at Carrying Value",
            usd(
                fact(f, D_10Q1_24, 70000000, Q1[1]),
                fact(f, D_10K_24, 80000000, FY24[1]),
            ),
        ),
        "LongTermDebtNoncurrent": concept(
            "Long-Term Debt, Excluding Current Maturities",
            usd(fact(f, D_10K_24, 110000000, FY24[1])),
        ),
        "DebtCurrent": concept("Debt, Current", usd(fact(f, D_10K_24, 15000000, FY24[1]))),
        "AccountsReceivableNetCurrent": concept(
            "Accounts Receivable, after Allowance for Credit Loss, Current",
            usd(
                fact(f, D_10K_24, 55000000, FY23[1]),
                fact(f, D_10K_24, 60000000, FY24[1]),
            ),
        ),
        "InventoryNet": concept(
            "Inventory, Net",
            usd(
                fact(f, D_10K_24, 35000000, FY23[1]),
                fact(f, D_10K_24, 45000000, FY24[1]),
            ),
        ),
        # Deliberately excluded (includes current maturities).
        "LongTermDebt": concept("Long-Term Debt", usd(fact(f, D_10K_24, 120000000, FY24[1]))),
        # Not in the mapping registry at all.
        "AccountsPayableCurrent": concept(
            "Accounts Payable, Current", usd(fact(f, D_10K_24, 45000000, FY24[1]))
        ),
        # A unit FinSight does not interpret.
        "NumberOfStores": concept("Number of Stores", {"Store": [fact(f, D_10K_24, 12, FY24[1])]}),
    }
    dei = {
        "EntityCommonStockSharesOutstanding": concept(
            "Entity Common Stock, Shares Outstanding",
            {"shares": [fact(f, D_10K_24, 20000000, "2024-10-25")]},
        )
    }
    return {
        "_fixture": NOTICE,
        "cik": int(DEVICES),
        "entityName": "Fixture Devices Inc. (SYNTHETIC)",
        "facts": {"dei": dei, "us-gaap": us_gaap},
    }


def submissions(
    cik: str,
    name: str,
    *,
    sic: str,
    sic_description: str,
    fiscal_year_end: str,
    tickers: list[str],
    exchanges: list[str],
    filings: list[tuple[str, str, str, str, str]],
    former_names: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """filings: (accession, form, filingDate, reportDate, primaryDocument)."""
    recent: dict[str, list[Any]] = {
        key: []
        for key in (
            "accessionNumber",
            "filingDate",
            "reportDate",
            "acceptanceDateTime",
            "act",
            "form",
            "fileNumber",
            "filmNumber",
            "items",
            "core_type",
            "size",
            "isXBRL",
            "isInlineXBRL",
            "primaryDocument",
            "primaryDocDescription",
        )
    }
    for accession, form, filed, report, document in filings:
        recent["accessionNumber"].append(accession)
        recent["filingDate"].append(filed)
        recent["reportDate"].append(report)
        recent["acceptanceDateTime"].append(f"{filed}T16:30:00.000Z")
        recent["act"].append("34")
        recent["form"].append(form)
        recent["fileNumber"].append("000-00000")
        recent["filmNumber"].append("00000000")
        recent["items"].append("2.02" if form == "8-K" else "")
        recent["core_type"].append(form)
        recent["size"].append(123456)
        recent["isXBRL"].append(0 if form == "8-K" else 1)
        recent["isInlineXBRL"].append(0 if form == "8-K" else 1)
        recent["primaryDocument"].append(document)
        recent["primaryDocDescription"].append(form)
    return {
        "_fixture": NOTICE,
        "cik": cik,
        "entityType": "operating",
        "sic": sic,
        "sicDescription": sic_description,
        "ownerOrg": "Synthetic Office",
        "insiderTransactionForOwnerExists": 0,
        "insiderTransactionForIssuerExists": 0,
        "name": name,
        "tickers": tickers,
        "exchanges": exchanges,
        "ein": "000000000",
        "description": "",
        "website": "",
        "investorWebsite": "",
        "category": "Large accelerated filer",
        "fiscalYearEnd": fiscal_year_end,
        "stateOfIncorporation": "DE",
        "stateOfIncorporationDescription": "DE",
        "addresses": {},
        "phone": "000-000-0000",
        "flags": "",
        "formerNames": former_names or [],
        "filings": {"recent": recent, "files": []},
    }


def devices_submissions() -> dict[str, Any]:
    rows = [
        (D_10KA_24, "10-K/A", "2025-01-15", "2024-09-28", "fxdv-20240928a.htm"),
        (D_10K_24, "10-K", "2024-11-01", "2024-09-28", "fxdv-20240928.htm"),
        (D_8K_24, "8-K", "2024-10-31", "2024-10-31", "fxdv-8k-20241031.htm"),
        (D_10Q3_24, "10-Q", "2024-08-02", "2024-06-29", "fxdv-20240629.htm"),
        (D_10Q2_24, "10-Q", "2024-05-03", "2024-03-30", "fxdv-20240330.htm"),
        (D_10Q1_24, "10-Q", "2024-02-02", "2023-12-30", "fxdv-20231230.htm"),
        # D_10K_23 is intentionally absent: it is "older" than the recent filing list, so the
        # pipeline must create its filing record from the companyfacts data.
    ]
    return submissions(
        DEVICES,
        "Fixture Devices Inc. (SYNTHETIC)",
        sic="3571",
        sic_description="Electronic Computers",
        fiscal_year_end="0928",
        tickers=["FXDV"],
        exchanges=["Nasdaq"],
        filings=rows,
        former_names=[
            {
                "name": "Fixture Gadgets Corp (SYNTHETIC)",
                "from": "2001-01-01T00:00:00.000Z",
                "to": "2015-06-30T00:00:00.000Z",
            }
        ],
    )


# --------------------------------------------------------------------------- company 2
# Fixture Industrial Corp.: December fiscal year whose FY2020 ends 2021-01-02 (53 weeks),
# pre-ASC 606 SalesRevenueNet then Revenues, a same-filing value conflict, a EUR fact, a
# subset-exceeds-total balance, one structurally invalid fact, negative equity, and a
# second-priority short-term investments concept.

I_10K_19 = accn(INDUSTRIAL, 2020, 3)
I_10K_20 = accn(INDUSTRIAL, 2021, 4)
I_FILINGS = {
    I_10K_19: ("10-K", 2019, "FY", "2020-02-20", "2019-12-28"),
    I_10K_20: ("10-K", 2020, "FY", "2021-02-25", "2021-01-02"),
}
I_FY19 = ("2018-12-30", "2019-12-28")
I_FY20 = ("2019-12-29", "2021-01-02")


def industrial_facts() -> dict[str, Any]:
    f = I_FILINGS
    bad = fact(f, I_10K_20, 5, I_FY20)
    bad["accn"] = "not-an-accession"
    us_gaap = {
        "SalesRevenueNet": concept(
            "Sales Revenue, Net", {"USD": [fact(f, I_10K_19, 800000, I_FY19)]}
        ),
        "Revenues": concept(
            "Revenues",
            {
                "USD": [
                    fact(f, I_10K_20, 1000000, I_FY20),
                    fact(f, I_10K_20, 1010000, I_FY20),  # conflicting value, same filing
                ],
                "EUR": [fact(f, I_10K_20, 700000, I_FY19)],
            },
        ),
        "Assets": concept("Assets", {"USD": [fact(f, I_10K_20, 400000, I_FY20[1])]}),
        "AssetsCurrent": concept(
            "Assets, Current", {"USD": [fact(f, I_10K_20, 500000, I_FY20[1])]}
        ),
        "OperatingIncomeLoss": concept(
            "Operating Income (Loss)", {"USD": [fact(f, I_10K_20, -20000, I_FY20), bad]}
        ),
        "NetIncomeLoss": concept(
            "Net Income (Loss) Attributable to Parent",
            {"USD": [fact(f, I_10K_19, 30000, I_FY19), fact(f, I_10K_20, -50000, I_FY20)]},
        ),
        # Negative equity: liabilities exceed assets.
        "StockholdersEquity": concept(
            "Stockholders' Equity Attributable to Parent",
            {"USD": [fact(f, I_10K_20, -100000, I_FY20[1])]},
        ),
        "Liabilities": concept("Liabilities", {"USD": [fact(f, I_10K_20, 500000, I_FY20[1])]}),
        # Second-priority concept for short-term investments.
        "MarketableSecuritiesCurrent": concept(
            "Marketable Securities, Current", {"USD": [fact(f, I_10K_20, 20000, I_FY20[1])]}
        ),
    }
    return {
        "_fixture": NOTICE,
        "cik": int(INDUSTRIAL),
        "entityName": "Fixture Industrial Corp. (SYNTHETIC)",
        "facts": {"us-gaap": us_gaap},
    }


def industrial_submissions() -> dict[str, Any]:
    return submissions(
        INDUSTRIAL,
        "Fixture Industrial Corp. (SYNTHETIC)",
        sic="3560",
        sic_description="General Industrial Machinery & Equipment",
        fiscal_year_end="1231",
        tickers=["FXIN", "FXIN-P"],
        exchanges=["NYSE", "NYSE"],
        filings=[
            (I_10K_20, "10-K", "2021-02-25", "2021-01-02", "fxin-20210102.htm"),
            (I_10K_19, "10-K", "2020-02-20", "2019-12-28", "fxin-20191228.htm"),
        ],
    )


# --------------------------------------------------------------------------- company 3
# Fixture Shell Holdings: submissions only; companyfacts returns 404 (no XBRL data).


def shell_submissions() -> dict[str, Any]:
    return submissions(
        SHELL,
        "Fixture Shell Holdings (SYNTHETIC)",
        sic="6770",
        sic_description="Blank Checks",
        fiscal_year_end="1231",
        tickers=[],
        exchanges=[],
        filings=[(accn(SHELL, 2024, 1), "S-1", "2024-03-01", "", "fxsh-s1.htm")],
    )


def tickers() -> dict[str, Any]:
    return {
        "_fixture": NOTICE,
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [
            [int(DEVICES), "Fixture Devices Inc. (SYNTHETIC)", "FXDV", "Nasdaq"],
            [int(INDUSTRIAL), "Fixture Industrial Corp. (SYNTHETIC)", "FXIN", "NYSE"],
            [int(INDUSTRIAL), "Fixture Industrial Corp. (SYNTHETIC)", "FXIN-P", "NYSE"],
            [int(SHELL), "Fixture Shell Holdings (SYNTHETIC)", "FXSH", None],
            # A ticker that resolves to the Devices CIK but is not in its submissions.
            [int(DEVICES), "Fixture Devices Inc. (SYNTHETIC)", "FXDW", "OTC"],
            ["not-a-cik", "Broken Row", "BRKN", "NYSE"],
        ],
    }


FILES = {
    f"SYNTHETIC_submissions_CIK{DEVICES}.json": devices_submissions,
    f"SYNTHETIC_companyfacts_CIK{DEVICES}.json": devices_facts,
    f"SYNTHETIC_submissions_CIK{INDUSTRIAL}.json": industrial_submissions,
    f"SYNTHETIC_companyfacts_CIK{INDUSTRIAL}.json": industrial_facts,
    f"SYNTHETIC_submissions_CIK{SHELL}.json": shell_submissions,
    "SYNTHETIC_company_tickers_exchange.json": tickers,
}


def main() -> None:
    for name, build in FILES.items():
        (HERE / name).write_text(json.dumps(build(), indent=1) + "\n")


if __name__ == "__main__":
    main()
