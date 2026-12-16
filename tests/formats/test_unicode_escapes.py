import pytest
import rdflib

import rdfcore
from rdfcore.exceptions import ParserError


@pytest.mark.parametrize("legacy, modern", [
    ("nt", "nt12"), ("nquads", "nq12"), ("turtle", "turtle12"), ("trig", "trig12"),
])
@pytest.mark.parametrize("escape", [r"\u0_41", r"\u+041", r"\U 0000041"])
def test_malformed_unicode_escape_is_never_decoded_as_a_hex_number(legacy, modern, escape):
    data = f'<urn:s> <urn:p> "{escape}" .'
    for lib in (rdflib, rdfcore):
        parsed = lib.Dataset().parse(data=data, format=legacy)
        assert [str(obj) for _, _, obj, _ in parsed.quads()] == [escape]
    with pytest.raises(ParserError, match="invalid Unicode escape"):
        rdfcore.Dataset().parse(data=data, format=modern)


@pytest.mark.parametrize("format", ["nt", "nquads"])
@pytest.mark.parametrize("escape", [r"\uWXYZ", r"\U0000WXYZ"])
def test_strict_rdf11_rejects_malformed_unicode_escapes(format, escape):
    data = f'<urn:s> <urn:p> "{escape}" .'
    with pytest.raises(ParserError, match="invalid Unicode escape"):
        rdfcore.Dataset().parse(data=data, format=format, strict=True)
