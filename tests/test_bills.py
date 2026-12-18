"""Bill descriptions: parsing the bill status file and attaching it to votes."""

from pathlib import Path

from pge.api import bills as api_bills
from pge.sources.bills.ingest import parse, plain_text, status_url

FIXTURE = Path(__file__).parent / "fixtures" / "bills" / "BILLSTATUS-119hr747.xml"


def test_status_url():
    assert status_url(119, "H.R. 747").endswith("/119/hr/BILLSTATUS-119hr747.xml")
    assert status_url(119, "S.J.Res. 12").endswith("/119/sjres/BILLSTATUS-119sjres12.xml")
    assert status_url(119, "PN25-56") is None


def test_plain_text():
    markup = "<p><strong>A &amp; B Act</strong></p><p>This bill does&nbsp;x.</p><ul><li>one</li></ul>"
    assert plain_text(markup) == "A & B Act\n\nThis bill does x.\n\none"


def test_parse_bill_status():
    bill = parse(FIXTURE.read_bytes(), 119, "H.R. 747", "https://example.test/x.xml")
    assert bill.title == "Stop Chinese Fentanyl Act of 2025"
    # The summary starts with what the bill does, not a repeat of its title.
    assert bill.summary.startswith("This bill subjects certain Chinese entities")
    assert (bill.sponsor_id, bill.sponsor_name, bill.sponsor_party) == (
        "pol:B001282", "Andy Barr", "R",
    )
    assert bill.policy_area == "International Affairs"
    assert bill.introduced == "2025-01-28"
    assert bill.url.endswith("/house-bill/747")


def test_blurb_keeps_whole_sentences():
    text = "First sentence here. " + "Second sentence is long. " * 30 + "\n\nNext paragraph."
    out = api_bills.blurb(text, limit=60)
    assert out.startswith("First sentence here.") and out.endswith(".")
    assert "Next paragraph" not in out
    assert api_bills.blurb(None) is None


def test_blurb_carries_on_into_a_list():
    text = "This bill modifies programs that address\n\nfarm loans;\n\ncrop insurance; and\n\nrural broadband."
    assert api_bills.blurb(text) == (
        "This bill modifies programs that address: farm loans; crop insurance; rural broadband."
    )
