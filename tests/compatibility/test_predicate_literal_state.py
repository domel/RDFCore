"""Predicate indexes retain the first equal object's representation."""
import pytest
import rdflib
import rdfcore


@pytest.mark.parametrize('language', [False, True])
@pytest.mark.parametrize('persistent', [False, True])
def test_predicate_object_representation(tmp_path, language, persistent):
    def exercise(lib, store=None):
        graph = lib.Graph(store=store) if store is not None else lib.Graph()
        s1, s2, p = map(lib.URIRef, ('urn:s1', 'urn:s2', 'urn:p'))
        a, b = ((lib.Literal('x', lang='EN'), lib.Literal('x', lang='en'))
                if language else (lib.Literal(1), lib.Literal('1', datatype=lib.XSD.integer)))
        graph.add((s1, p, a))
        graph.add((s2, p, b))
        def snapshot():
            return sorted((str(s), o.language, o.ill_typed)
                          for s, _, o in graph.triples((None, p, None)))
        results = [snapshot()]
        graph.remove((s1, p, None))
        results.append(snapshot())
        if store is not None:
            identifier = graph.identifier
            store.close()
            store = rdfcore.SQLiteStore(tmp_path / 'terms.db')
            graph = lib.Graph(store=store, identifier=identifier)
        results.append(snapshot())
        graph.remove((None, p, None))
        graph.add((s2, p, b))
        results.append(snapshot())
        if store is not None:
            store.close()
        return results
    expected = exercise(rdflib)
    store = rdfcore.SQLiteStore(tmp_path / 'terms.db') if persistent else None
    assert exercise(rdfcore, store) == expected


@pytest.mark.parametrize('language', [False, True])
def test_equal_objects_across_contexts_follow_rdflib_query_patterns(language):
    def exercise(lib, store=None):
        dataset = lib.Dataset() if store is None else lib.Dataset(store=store)
        try:
            s, p, a_id, b_id = map(lib.URIRef, ('urn:s', 'urn:p', 'urn:a', 'urn:b'))
            if language:
                first, second, query = (lib.Literal('x', lang=tag) for tag in ('EN', 'en', 'En'))
            else:
                first = lib.Literal(1)
                second = lib.Literal('1', datatype=lib.XSD.integer)
                query = lib.Literal(second)
            a, b = dataset.graph(a_id), dataset.graph(b_id)
            a.add((s, p, first))
            b.add((s, p, second))
            patterns = [(x, y, z) for x in (None, s) for y in (None, p) for z in (None, query)]

            def snapshot():
                return [
                    [(o.language, o.ill_typed) for _, _, o in b.triples(pattern)]
                    for pattern in patterns
                ]

            before = snapshot()
            a.remove((s, p, None))
            return before, snapshot()
        finally:
            dataset.close()

    expected = exercise(rdflib)
    assert exercise(rdfcore) == expected
    assert exercise(rdfcore, rdfcore.SQLiteStore()) == expected
