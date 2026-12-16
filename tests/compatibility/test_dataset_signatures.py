import rdflib
import rdfcore


def test_dataset_default_serialization_keeps_named_graph():
    for module in (rdflib, rdfcore):
        dataset = module.Dataset()
        dataset.add(
            (
                module.URIRef("urn:s"),
                module.URIRef("urn:p"),
                module.Literal("x"),
                module.URIRef("urn:g"),
            )
        )
        result = dataset.serialize()
        parsed = module.Dataset().parse(data=result, format="trig")
        assert len(list(parsed.quads())) == 1
        assert next(parsed.quads())[3] == module.URIRef("urn:g")


def test_dataset_mutation_keyword_arguments():
    for module in (rdflib, rdfcore):
        dataset = module.Dataset()
        key = module.URIRef("urn:g")
        triple = (module.URIRef("urn:s"), module.URIRef("urn:p"), module.Literal("x"))
        dataset.add_graph(g=key)
        assert dataset.add(triple_or_quad=(*triple, key)) is dataset
        assert len(dataset) == 1
        assert dataset.remove(triple_or_quad=triple) is dataset
        assert len(dataset) == 0
        assert dataset.remove_graph(g=key) is dataset


def test_remove_graph_none_preserves_default_and_named_triples():
    for module, options in (
        (rdflib, {}), (rdfcore, {}), (rdfcore, {"store": rdfcore.SQLiteStore()}),
    ):
        dataset = module.Dataset(**options)
        try:
            triple = (module.URIRef("urn:s"), module.URIRef("urn:p"), module.Literal("value"))
            named = module.URIRef("urn:g")
            dataset.add(triple)
            dataset.add((*triple, named))
            before = set(dataset.quads())
            assert len(before) == 2
            assert dataset.remove_graph(None) is dataset
            assert set(dataset.quads()) == before
        finally:
            dataset.close()


def test_remove_graph_normalizes_text_identifiers():
    for module, options in (
        (rdflib, {}), (rdfcore, {}), (rdfcore, {"store": rdfcore.SQLiteStore()}),
    ):
        dataset = module.Dataset(**options)
        try:
            name = "urn:named"
            triple = (module.URIRef("urn:s"), module.URIRef("urn:p"), module.Literal("value"))
            dataset.add(triple)
            dataset.add((*triple, module.URIRef(name)))
            assert dataset.remove_graph(name) is dataset
            assert list(dataset.quads()) == [(*triple, dataset.default_graph.identifier)]
            assert set(str(graph.identifier) for graph in dataset.graphs()) == {
                str(dataset.default_graph.identifier)
            }
        finally:
            dataset.close()
