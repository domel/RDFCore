"""RDF 1.2 Turtle serializer."""

from ...serializer import Serializer, text_output, write_output
from ...term import BNode, Literal, TripleTerm, URIRef
from .turtle import _relativize, _safe_iris


class Turtle12Serializer(Serializer):
    def serialize(self, stream=None, base=None, encoding=None, canonical=False, rdf_version="auto", mode="pretty", **kwargs):
        safe = _safe_iris(kwargs, True)
        if base is None:
            base = self.store.base
        if mode == "stream":
            from ...streaming import TurtleStreamingWriter
            from ...rdf_version import required_rdf_version
            stream_version = required_rdf_version(self.store) if rdf_version == 'auto' else rdf_version
            if stream is None:
                from io import BytesIO, StringIO
                stream = BytesIO() if encoding else StringIO()
                capture = True
            else:
                capture = False
            use_text = text_output(stream, encoding, kwargs.get('text_output'))
            writer = TurtleStreamingWriter(stream, encoding=encoding or "utf-8", rdf_version=stream_version,
                                           base=base, safe_iris=safe, text_output=use_text, canonical=canonical)
            for triple in self.store.triples((None, None, None)):
                writer.add(triple)
            writer.close()
            return stream.getvalue() if capture else stream
        if mode != "pretty":
            raise ValueError("mode must be 'pretty' or 'stream'")
        from ...rdf_version import required_rdf_version, validate_rdf_version

        requested = validate_rdf_version(rdf_version)
        required = required_rdf_version(self.store)
        if (requested == "1.1" and required != "1.1") or (requested == "1.2-basic" and required == "1.2"):
            raise ValueError(f"RDF {required} data cannot be serialized as {requested}")
        version = required if requested == "auto" else requested
        manager = self.store.namespace_manager
        lines = []
        if not canonical and version != "1.1":
            lines.append(f'VERSION "{version}"\n')
        if base:
            lines.append(f'@base {URIRef(base).n3()} .\n')
        for prefix, namespace in manager.namespaces():
            lines.append(f"@prefix {prefix}: <{namespace}> .\n")
        if manager._prefixes:
            lines.append("\n")
        triples = sorted(self.store.triples((None, None, None)), key=lambda triple: tuple(str(item) for item in triple))
        lines.extend(
            f"{_term(subject, manager, canonical, base, safe)} {_term(predicate, manager, canonical, base, safe)} "
            f"{_term(obj, manager, canonical, base, safe)} .\n"
            for subject, predicate, obj in triples
        )
        value = "".join(lines)
        if stream is None:
            return value.encode(encoding) if encoding else value
        write_output(stream, value, encoding, kwargs.get('text_output'))
        return stream


def _term(term, manager, canonical=False, base=None, safe=True):
    if isinstance(term, URIRef):
        relative = _relativize(term, base, safe)
        if relative != term:
            return relative.n3()
        return manager.normalizeUri(term)
    if isinstance(term, BNode):
        return term.n3()
    if isinstance(term, TripleTerm):
        return "<<( " + " ".join(_term(item, manager, canonical, base, safe) for item in term) + " )>>"
    if isinstance(term, Literal):
        return _literal(term, manager=manager, canonical=canonical)
    raise TypeError(f"unsupported RDF term: {term!r}")


def _literal(term, *, manager=None, canonical=False):
    # Short strings escape line breaks and avoid an ambiguous long-string
    # delimiter after a trailing backslash followed by a quote.
    if '\n' in term and term.endswith('\\"'):
        from .nt12 import _term as line_term
        return line_term(term, canonical=canonical)
    if canonical and term.language is not None:
        text = '"' + _escape_literal(str(term)) + '"@' + term.language.lower()
        if term.direction is not None:
            text += "--" + term.direction
        return text
    return term.n3(manager)


def _escape_literal(value):
    simple = {"\\": "\\\\", '"': '\\"', "\t": "\\t", "\b": "\\b", "\n": "\\n", "\r": "\\r", "\f": "\\f"}
    return "".join(simple.get(char, char) for char in value)


__all__ = ["Turtle12Serializer"]
