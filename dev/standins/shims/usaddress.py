"""Crude stand-in for usaddress (local verification only)."""
import re
from collections import OrderedDict
class RepeatedLabelError(Exception):
    parsed_string = []
def tag(s):
    m = re.match(r"^\s*(\d+\S*)\s+(.+?),\s*(.*?),?\s*NY\s*(\d{5})?\s*$", s)
    if not m:
        return OrderedDict([("StreetName", s)]), "Ambiguous"
    d = OrderedDict([("AddressNumber", m.group(1)), ("StreetName", m.group(2)), ("PlaceName", m.group(3)), ("StateName", "NY")])
    if m.group(4): d["ZipCode"] = m.group(4)
    return d, "Street Address"
