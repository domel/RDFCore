from io import RawIOBase

import pytest

from rdfcore import Dataset, Literal, URIRef


class ShortSink(RawIOBase):
    def __init__(self, limit):
        super().__init__()
        self.limit = limit
        self.data = bytearray()

    def write(self, data):
        chunk = data[:self.limit]
        self.data.extend(chunk)
        return len(chunk)


@pytest.mark.parametrize("format, options", [
    ("nt", {}), ("turtle", {}), ("trig", {}), ("nquads", {}), ("xml", {}),
    ("nt12", {}), ("turtle12", {"mode": "stream"}), ("trig12", {"mode": "stream"}),
    ("nq12", {}), ("xml12", {}),
])
def test_serializer_writes_entire_document_to_short_writing_sink(format, options):
    dataset = Dataset()
    dataset.add((URIRef("urn:s"), URIRef("urn:p"), Literal("résumé")))
    sink = ShortSink(4)
    assert dataset.serialize(sink, format=format, encoding="utf-8", **options) is dataset
    assert bytes(sink.data) == dataset.serialize(format=format, encoding="utf-8", **options)
    assert not sink.closed


def test_serializer_raises_if_sink_makes_no_progress():
    sink = ShortSink(0)
    with pytest.raises(OSError, match="write progress"):
        Dataset().serialize(sink, format="xml12")
    assert not sink.closed
