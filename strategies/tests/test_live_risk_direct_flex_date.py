"""The direct Flex read keeps the statement date (it dropped it until 22 Dec
2026, which published every book as STALE with no date)."""
from tradepro_strategies.cli import live_risk as LR

SEND = "<FlexStatementResponse><Status>Success</Status><ReferenceCode>123</ReferenceCode><Url>https://example.invalid/GetStatement</Url></FlexStatementResponse>"
BODY = """<FlexQueryResponse><FlexStatements><FlexStatement><OpenPositions>
<OpenPosition symbol="AAA" assetCategory="STK" position="10" costBasisPrice="1" markPrice="2" fifoPnlUnrealized="10" currency="USD" conid="1" reportDate="20261221" levelOfDetail="SUMMARY"/>
<OpenPosition symbol="AAA" assetCategory="STK" position="10" reportDate="20261221" levelOfDetail="LOT"/>
<OpenPosition symbol="BBB" assetCategory="STK" position="5" conid="2" reportDate="2026-12-21" levelOfDetail="SUMMARY"/>
<OpenPosition symbol="CCC" assetCategory="STK" position="5" conid="3" reportDate="garbage" levelOfDetail="SUMMARY"/>
</OpenPositions></FlexStatement></FlexStatements></FlexQueryResponse>"""


class _R:
    def __init__(self, text): self.text = text


def test_direct_flex_read_keeps_the_statement_date(monkeypatch):
    monkeypatch.setattr(LR.requests, "get",
                        lambda url, **k: _R(SEND if "SendRequest" in url else BODY))
    rows = LR._flex_direct("tok", "q")
    assert [r["symbol"] for r in rows] == ["AAA", "BBB", "CCC"]
    assert [r["reportDate"] for r in rows] == ["2026-12-21", "2026-12-21", None]
    assert LR.build(rows)["artifact"]["report_date"] == "2026-12-21"


def test_flex_date_shapes():
    assert LR._flex_date("20261221") == "2026-12-21"
    assert LR._flex_date("2026-12-21") == "2026-12-21"
    assert LR._flex_date(None) is None and LR._flex_date("") is None and LR._flex_date("x") is None
