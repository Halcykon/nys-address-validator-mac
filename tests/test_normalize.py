from validator.normalize import from_parts, house_key, parse_full, street_key, zip_key
from validator.router import borough_for


def test_street_key_equivalents():
    assert street_key("West 42nd Street") == street_key("W 42 ST") == "W 42 ST"
    assert street_key("Saint Paul St.") == street_key("ST PAUL STREET")
    assert street_key("Avenue of the Americas") == "AVENUE OF THE AMERICAS"
    assert street_key("Main Street West") == "MAIN ST W"
    assert street_key("Fifth Avenue") == "5 AVE"


def test_house_and_zip():
    assert house_key("0012") == "12"
    assert house_key("37-15") == "37-15"
    assert zip_key("6390") == "06390"
    assert zip_key("12207-1234") == "12207"
    assert zip_key("122071234") == "12207"
    assert zip_key("12207.0") == "12207"
    assert zip_key("") == ""


def test_from_parts_moves_number_and_unit():
    a = from_parts(None, "123 Main St Apt 4B", None, "Albany", "12207")
    assert (a.house, a.unit) == ("123", "APT 4B")
    assert a.street_key == "MAIN ST"


def test_parse_full():
    a = parse_full("268 West 42nd Street Apt 4B, New York NY 10036")
    assert a.house_key == "268"
    assert a.street_key == "W 42 ST"
    assert a.unit == "APT 4B"
    assert a.zip_key == "10036"


def test_router():
    assert borough_for(from_parts("1", "x", city="Brooklyn")) == 3
    assert borough_for(from_parts("1", "x", zip="11101")) == 4
    assert borough_for(from_parts("1", "x", city="Astoria")) == 4
    assert borough_for(from_parts("1", "x", city="New York", zip="12207")) is None
    assert borough_for(from_parts("1", "x", city="Albany", zip="12207")) is None


def test_street_display_adds_ordinals():
    from validator.normalize import street_display
    cases = {
        "9 AVENUE": "9TH AVENUE", "WEST 42 STREET": "WEST 42ND STREET", "1 AVENUE": "1ST AVENUE",
        "BEACH 116 STREET": "BEACH 116TH STREET", "E 23 ST": "E 23RD ST", "11 AVENUE": "11TH AVENUE",
        "12 ST": "12TH ST", "113 ST": "113TH ST", "East 5 Street": "East 5th Street",
        "8TH AVE": "8TH AVE", "BROADWAY": "BROADWAY", "AVENUE C": "AVENUE C",
        # Route and road numbers are not ordinals.
        "ROUTE 9": "ROUTE 9", "COUNTY ROAD 5": "COUNTY ROAD 5", "STATE ROUTE 9 HWY": "STATE ROUTE 9 HWY",
        "STATE HIGHWAY 25A": "STATE HIGHWAY 25A", "PIER 40": "PIER 40",
    }
    for raw, want in cases.items():
        assert street_display(raw) == want, raw


def test_ordinal_before_house_number_is_dropped():
    # "30th 400 E 30th" was read as house "30TH400" (and then as house 30).
    from validator.normalize import from_parts, parse_full
    for raw in ("30th 400 E 30th", "30th 400 E 30th St, New York, NY 10016"):
        a = parse_full(raw)
        assert (a.house, a.street_key) == ("400", "E 30 ST" if "St" in raw else "E 30"), raw
    assert from_parts(street="30th 400 E 30th St").house == "400"
    assert from_parts(house="30th 400", street="E 30th St").house == "400"
    assert parse_full("37-15 82nd St").house == "37-15"
    a = parse_full("1st 400 1st Ave")
    assert (a.house, a.street_key) == ("400", "1 AVE")
    assert parse_full("1st Ave").house == ""
