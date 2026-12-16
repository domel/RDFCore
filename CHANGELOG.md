# RDFCore changelog

## [1.0.5](https://github.com/domel/RDFCore/releases/tag/v1.0.5)

- Accept blank node labels starting with an underscore and CR record separators
  in RDF 1.1 N-Triples and N-Quads, including streamed input.
- Preserve RDFLib's literal representation in Memory pattern queries across
  graph contexts, including language tag spelling and `ill_typed`.
- Check the complete W3C execution inventory for each pinned snapshot.

## [1.0.4](https://github.com/domel/RDFCore/releases/tag/v1.0.4)

- Preserve dataset contents when `remove_graph(None)` is called.
- Roll back SQLite removals when triples or lexical metadata cannot be deleted.
- Accept text graph identifiers in `Dataset.remove_graph()`.
- Complete partial writes and raise an error when a sink stops accepting data.
- Use RDF 1.1 as the interoperability downgrade target for legacy serializers
  when `rdf_version` is automatic.
- Validate the hexadecimal digits in RDF 1.2 Unicode escapes. Legacy parsers
  preserve malformed literal sequences covered by RDFLib compatibility tests.
- Match RDF/XML 1.2 declarations to text stream encoding and reject conflicts
  before writing.
- Preserve multiline literals ending in a backslash and a quote in Turtle and TriG 1.2 output.

## [1.0.3](https://github.com/domel/RDFCore/releases/tag/v1.0.3)

- Memory and SQLite preserve the first equal literal in queries that bind only
  the predicate, matching RDFLib for language spelling and `ill_typed`.
  SQLite uses available metadata when opening older databases.

## [1.0.2](https://github.com/domel/RDFCore/releases/tag/v1.0.2)

- Detect N-Quads from `.nq` paths and infer formats from named `file=` streams.
- Preserve graph subclasses in set operations and namespace bindings in unions.
- Match RDFLib when removing triples with plain string or numeric patterns
  from SQLite.
- Preserve native Python objects in literals and retain literal diagnostics
  across SQLite reads, rollback and reopen.

## [1.0.1](https://github.com/domel/RDFCore/releases/tag/v1.0.1)

- Resolve relative IRIs against local files and named streams like RDFLib.
- Reject directional literals in RDF 1.1 N-Triples and N-Quads output.
  RDF 1.2 serializers preserve direction.

## [1.0.0](https://github.com/domel/RDFCore/releases/tag/v1.0.0)

- Stabilize the documented RDFCore API. RDFLib compatibility and RDF 1.2
  support cover the scope described in the [README](README.md) and
  [compatibility table](Compare_with_rdflib.md).
