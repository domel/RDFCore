from rdfcore import BNode, Graph, URIRef


def test_ntriples_parser_accepts_unicode_escapes_and_numeric_blank_nodes():
    graph = Graph().parse(
        data="<http://example.org/\\u0073> <http://example.org/p> _:1 .\n", format="nt"
    )
    subject, predicate, obj = next(iter(graph))
    assert subject == URIRef("http://example.org/s")
    assert predicate == URIRef("http://example.org/p")
    assert isinstance(obj, BNode)


def test_legacy_line_formats_accept_leading_underscore_and_cr_records():
    import rdflib
    import rdfcore

    for format, graph_name in (("nt", ""), ("nquads", " <urn:g>")):
        data = (
            f'_:_b <urn:p> "first"{graph_name} .\r'
            f'_:_b <urn:p> "second"{graph_name} .\r\n'
            f'_:_b <urn:p> "third"{graph_name} .\n'
        )
        for lib in (rdflib, rdfcore):
            parsed = lib.Dataset() if graph_name else lib.Graph()
            parsed.parse(data=data, format=format)
            triples = list(parsed.graph(lib.URIRef("urn:g"))) if graph_name else list(parsed)
            assert len({subject for subject, _, _ in triples}) == 1
            assert sorted(str(obj) for _, _, obj in triples) == ["first", "second", "third"]


def test_legacy_line_streaming_handles_split_record_separators():
    from io import BytesIO

    from rdfcore import parse_stream

    class ByteReader(BytesIO):
        def read(self, size=-1):
            return super().read(min(size, 1))

    for format, graph_name in (("nt", ""), ("nquads", " <urn:g>")):
        data = (
            f'_:_b <urn:p> "é"{graph_name} .\r'
            f'_:_b <urn:p> "x"{graph_name} .\r\n'
            f'_:_b <urn:p> "y"{graph_name} .'
        )
        rows = list(parse_stream(ByteReader(data.encode("utf-8")), format))
        assert [str(row[2]) for row in rows] == ["é", "x", "y"]
        assert len({row[0] for row in rows}) == 1
