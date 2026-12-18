import xml.etree.ElementTree as ET
import pytest

from astrax_engine.io.exporters import export_ades_psv, export_ades_xml


def _sample_rows():
    return [
        {
            "id": 42,
            "ra": 184.12345,
            "dec": -12.34567,
            "obs_time": "2026-06-15T04:12:30.500",
            "snr": 18.5,
            "magnitude": 19.42,
            "filter_name": "r",
            "classification": "confirmed",
            "metadata_json": {"track_id": 7},
        }
    ]


def test_ades_psv_valid_format():
    psv = export_ades_psv(_sample_rows(), observatory_code="G96", observer="N. Ghosh")
    assert "# version=2022" in psv
    assert "! mpcCode G96" in psv
    assert "|AX00007|CCD|G96|2026-06-15T04:12:30.500Z|184.1234500|-12.3456700|" in psv


def test_ades_xml_valid_format():
    xml_out = export_ades_xml(_sample_rows(), observatory_code="500")
    root = ET.fromstring(xml_out)
    assert root.tag == "ades"
    optical = root.findall(".//optical")
    assert len(optical) == 1
    assert optical[0].findtext("trkSub") == "AX00007"
    assert optical[0].findtext("stn") == "500"


def test_ades_rejects_invalid_station_or_missing_wcs():
    with pytest.raises(ValueError, match="observatory"):
        export_ades_psv(_sample_rows(), observatory_code="INVALID")
    with pytest.raises(ValueError, match="celestial RA/Dec"):
        export_ades_xml([{"id": 1, "ra": None, "dec": None}])
