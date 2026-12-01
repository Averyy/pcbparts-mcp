"""0.10.16: mouser_get_part results add suggested_replacement, Mouser's replacement for an NRND or
obsolete part, only when it names one. The rest of what Mouser's reply carries (lead time, tariff
codes, ECCN, country of origin) stays out. Shape from a real reply (2026-12-01)."""

from pcbparts_mcp.mouser import _normalize_part

MOUSER_NRND = {
    "MouserPartNumber": "556-ATMEGA328P-AU", "ManufacturerPartNumber": "ATMEGA328P-AU",
    "Manufacturer": "Microchip Technology", "AvailabilityInStock": "12819", "Min": "1",
    "LifecycleStatus": "Not Recommended for New Designs", "SuggestedReplacement": "556-ATMEGA328PB-AU",
    "LeadTime": "63 Days", "ROHSStatus": "RoHS Compliant",
    "ProductCompliance": [{"ComplianceName": "USHTS", "ComplianceValue": "8542310015"},
                          {"ComplianceName": "ECCN", "ComplianceValue": "EAR99"}],
    "TradeCompliance": [{"ComplianceName": "Country of Origin", "ComplianceValue": "Thailand"}],
    "PriceBreaks": [{"Quantity": 1, "Price": "$2.89", "Currency": "USD"}],
}


def test_replacement():
    row = _normalize_part(MOUSER_NRND)
    assert (row["suggested_replacement"], row["lifecycle_status"]) == ("556-ATMEGA328PB-AU", "nrnd")


def test_rest_left_out():
    row = _normalize_part(MOUSER_NRND)
    assert not {"lead_time_weeks", "hts", "eccn", "country_of_origin", "ProductCompliance", "TradeCompliance"} & set(row)


def test_absent_when_not_named():
    for value in ("", "  ", None):
        assert "suggested_replacement" not in _normalize_part({**MOUSER_NRND, "SuggestedReplacement": value})
