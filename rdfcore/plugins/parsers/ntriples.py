"""RDF 1.1 N-Triples parser."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from ...exceptions import ParserError
from ...parser import Parser
from ...term import BNode, Literal, TripleTerm, URIRef


_IRI = re.compile(r"<((?:[^<>]|\\.)*)>")
_BNODE = re.compile(r"_:([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?)")
_PN_BASE = ('A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d'
            '\u037f-\u1fff\u200c-\u200d\u2070-\u218f\u2c00-\u2fef'
            '\u3001-\ud7ff\uf900-\ufdcf\ufdf0-\ufffd\U00010000-\U000effff')
_PN_CHARS = _PN_BASE + '_0-9\u00b7\u0300-\u036f\u203f-\u2040-'
_BNODE12 = re.compile(r'_:(['+_PN_BASE+r'_0-9](?:['+_PN_CHARS+r'.]*['+_PN_CHARS+r'])?)')
_HEX = re.compile(r"[0-9A-Fa-f]+")
_LANG = re.compile(r"@[A-Za-z]+(?:-[A-Za-z0-9]+)*(?:--(?:ltr|rtl))?")


class _PreservedBNodes(dict):
    def setdefault(self, key, default=None):
        return super().setdefault(key, BNode(key))


class NTParser(Parser):
    rdf_version = "1.1"

    def parse(self, source, sink, **kwargs):
        stream = source.getCharacterStream()
        if stream is None:
            stream = source.getByteStream()
        if stream is None:
            raise ParserError("N-Triples source has no readable stream")
        self._strict = kwargs.get('strict', False)
        bnode_map = _PreservedBNodes() if kwargs.get('preserve_bnode_ids', False) else {}
        lines = _rdf12_lines(stream) if self.rdf_version == '1.2' else stream
        for line_number, raw_line in enumerate(lines, 1):
            try:
                if isinstance(raw_line, bytes):
                    raw_line = raw_line.decode("utf-8")
                self._parse_line(raw_line, sink, line_number, bnode_map)
            except ParserError:
                raise
            except (UnicodeDecodeError, ValueError) as error:
                raise ParserError(f"line {line_number}: {error}") from error
        # RDFLib's NTParser closes its reader after a successful parse only.
        # Keep the explicit RDF 1.2 streaming extension's ownership unchanged.
        if self.rdf_version == "1.1" and self.store is not None:
            stream.close()
        return sink

    def _parse_line(self, line, sink, line_number, bnode_map):
        text = line.strip()
        if not text or text.startswith("#"):
            return
        position = 0
        subject, position = _term(text, position, line_number, "subject", bnode_map)
        position = _spaces(text, position)
        predicate, position = _term(text, position, line_number, "predicate", bnode_map)
        position = _spaces(text, position)
        obj, position = _term(text, position, line_number, "object", bnode_map,
                              strict=self._strict)
        position = _spaces(text, position)
        if position >= len(text) or text[position] != ".":
            raise ParserError(f"line {line_number}: expected final '.'")
        position = _spaces(text, position + 1)
        if position < len(text) and text[position] == "#":
            position = len(text)
        if position != len(text):
            raise ParserError(f"line {line_number}: expected final '.'")
        if not isinstance(subject, (URIRef, BNode)) or not isinstance(predicate, URIRef):
            raise ParserError(f"line {line_number}: invalid subject or predicate")
        sink.add((subject, predicate, obj))


class NT12Parser(NTParser):
    """RDF 1.2 N-Triples parser, retaining the RDF 1.1 line-oriented core."""

    rdf_version = "1.2"

    def parse(self, source, sink, **kwargs):
        from ...rdf_version import validate_rdf_version

        self._requested_version = validate_rdf_version(kwargs.get("rdf_version", "auto"))
        self._announced_version = 'auto'
        return super().parse(source, sink, **kwargs)

    def _parse_line(self, line, sink, line_number, bnode_map):
        text = _rdf12_line(line, line_number)
        if not text or text.startswith("#"):
            return
        if text.startswith("VERSION"):
            self._parse_version(text, line_number)
            return
        position = 0
        subject, position = _term(text, position, line_number, "subject", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        predicate, position = _term(text, position, line_number, "predicate", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        obj, position = _term(text, position, line_number, "object", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        if position >= len(text) or text[position] != ".":
            raise ParserError(f"line {line_number}: expected final '.'")
        position = _spaces(text, position + 1)
        if position < len(text) and text[position] == "#":
            position = len(text)
        if position != len(text):
            raise ParserError(f"line {line_number}: expected final '.'")
        if not isinstance(subject, (URIRef, BNode)) or not isinstance(predicate, URIRef):
            raise ParserError(f"line {line_number}: invalid subject or predicate")
        self._validate_rdf_version(obj, line_number)
        sink.add((subject, predicate, obj))

    def _parse_version(self, text, line_number):
        match = re.fullmatch(r'VERSION[ \t]*("(?:[^"\\\r\n]|\\.)*")[ \t]*(?:#.*)?', text)
        if match is None:
            raise ParserError(f"line {line_number}: invalid VERSION declaration")
        version, _ = _literal(match.group(1), 0, line_number)
        if version not in {'1.1', '1.2-basic', '1.2'}:
            raise ParserError(f'line {line_number}: unsupported VERSION declaration')
        self._announced_version = version

    def _validate_rdf_version(self, term, line_number):
        from ...rdf_version import version_allows

        def required(value):
            if isinstance(value, TripleTerm):
                return "1.2"
            if isinstance(value, Literal) and value.direction is not None:
                return "1.2-basic"
            return "1.1"

        needed = required(term)
        if (not version_allows(self._requested_version, needed)
                or not version_allows(self._announced_version, needed)):
            raise ParserError(f"line {line_number}: {needed} term exceeds rdf_version={self._requested_version!r}")


W3CNTriplesParser = NTParser
ParseError = ParserError


def _spaces(text, position):
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _rdf12_lines(stream):
    """Incremental UTF-8 records; CR, LF and CRLF are EOL, never whitespace."""
    from ...tokenizer import ChunkReader
    pieces, trailing_cr = [], False
    try:
        for chunk in ChunkReader(stream):
            if trailing_cr and chunk.startswith('\n'):
                chunk = chunk[1:]
            trailing_cr = chunk.endswith('\r')
            parts = chunk.replace('\r\n', '\n').replace('\r', '\n').split('\n')
            pieces.append(parts[0])
            if len(parts) > 1:
                yield ''.join(pieces)
                yield from parts[1:-1]
                pieces = [parts[-1]]
        if pieces and any(pieces):
            yield ''.join(pieces)
    except UnicodeError as error:
        raise ParserError('invalid UTF-8 input') from error


def _rdf12_line(line, line_number):
    """Validate scalar values and horizontal space without touching literals."""
    if any(0xD800 <= ord(char) <= 0xDFFF for char in line):
        raise ParserError(f'line {line_number}: surrogate code point')
    index, state = 0, None
    while index < len(line):
        char = line[index]
        if state:
            if char == '\\':
                index += 2
                continue
            if char == state:
                state = None
        elif char == '#':
            break
        elif line.startswith('<<(', index):
            index += 3
            continue
        elif char == '<':
            state = '>'
        elif char == '"':
            state = '"'
        elif char.isspace() and char not in ' \t\r\n':
            raise ParserError(f'line {line_number}: only horizontal XML whitespace is allowed')
        index += 1
    return line.strip(' \t\r\n')


def _required_spaces(text, position, line_number):
    end = _spaces(text, position)
    if end == position:
        raise ParserError(f"line {line_number}: expected whitespace")
    return end


def _term(text, position, line_number, role, bnode_map, allow_rdf12=False, *, strict=False):
    position = _spaces(text, position)
    if position >= len(text):
        raise ParserError(f"line {line_number}: missing {role}")
    if allow_rdf12 and text.startswith("<<(", position):
        subject, position = _term(text, position + 3, line_number, "triple subject", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        predicate, position = _term(text, position, line_number, "triple predicate", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        obj, position = _term(text, position, line_number, "triple object", bnode_map, allow_rdf12=True)
        position = _spaces(text, position)
        if not text.startswith(")>>", position):
            raise ParserError(f"line {line_number}: unterminated triple term")
        position += 3
        if not isinstance(subject, (URIRef, BNode)) or not isinstance(predicate, URIRef):
            raise ParserError(f"line {line_number}: invalid triple term subject or predicate")
        return TripleTerm(subject, predicate, obj), position
    if text[position] == "<":
        match = _IRI.match(text, position)
        if not match:
            raise ParserError(f"line {line_number}: invalid IRI")
        raw_value = match.group(1)
        if any(ord(char) <= 0x20 or char in '<>"{}|^`' for char in raw_value if char != "\\"):
            raise ParserError(f"line {line_number}: invalid IRI")
        value = _unescape(raw_value, line_number)
        if not urlparse(value).scheme:
            raise ParserError(f"line {line_number}: IRI must be absolute")
        if any(ord(char) <= 0x20 or char in '<>"{}|^`\\' for char in value):
            raise ParserError(f"line {line_number}: invalid IRI")
        return URIRef(value), match.end()
    if text.startswith("_:", position):
        match = (_BNODE12 if allow_rdf12 else _BNODE).match(text, position)
        if not match:
            raise ParserError(f"line {line_number}: invalid blank node")
        label = match.group(1)
        return bnode_map.setdefault(label, BNode()), match.end()
    if text[position] == '"':
        lexical, end = _literal(text, position, line_number,
                                preserve_invalid_unicode=not (allow_rdf12 or strict))
        if allow_rdf12:
            end = _spaces(text, end)
        lang = None
        datatype = None
        if end < len(text) and text[end] == "@":
            match = _LANG.match(text, end)
            if not match:
                raise ParserError(f"line {line_number}: invalid language tag")
            lang = match.group(0)[1:]
            end = match.end()
        elif text.startswith("^^", end):
            datatype, end = _term(text, end + 2, line_number, "datatype", bnode_map, allow_rdf12=allow_rdf12)
            if not isinstance(datatype, URIRef):
                raise ParserError(f"line {line_number}: datatype must be an IRI")
        direction = None
        if lang is not None and "--" in lang:
            lang, direction = lang.split("--", 1)
        if allow_rdf12:
            if datatype is not None and str(datatype) in {
                'http://www.w3.org/1999/02/22-rdf-syntax-ns#langString',
                'http://www.w3.org/1999/02/22-rdf-syntax-ns#dirLangString',
            }:
                raise ParserError(f'line {line_number}: language literal requires a language tag')
            if lang is not None and re.fullmatch(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*', lang) is None:
                raise ParserError(f'line {line_number}: invalid language tag')
        if direction is not None and not allow_rdf12:
            raise ParserError(f"line {line_number}: directional literal requires RDF 1.2")
        return Literal(lexical, lang=lang, datatype=datatype,
                       normalize=False if allow_rdf12 else None, direction=direction), end
    raise ParserError(f"line {line_number}: invalid {role}")


def _literal(text, position, line_number, *, preserve_invalid_unicode=False):
    index = position + 1
    output = []
    while index < len(text):
        char = text[index]
        if char == '"':
            return "".join(output), index + 1
        if char == "\\":
            if index + 1 >= len(text):
                break
            size = 6 if text[index + 1] == "u" else 10 if text[index + 1] == "U" else 2
            output.append(_unescape(text[index:index + size], line_number,
                                    preserve_invalid_unicode=preserve_invalid_unicode))
            index += size
        else:
            if char in "\r\n":
                raise ParserError(f"line {line_number}: newline in literal")
            output.append(char)
            index += 1
    raise ParserError(f"line {line_number}: unterminated literal")


def _unescape(value, line_number, *, preserve_invalid_unicode=False):
    result = []
    index = 0
    while index < len(value):
        if value[index] != "\\":
            result.append(value[index])
            index += 1
            continue
        if index + 1 >= len(value):
            raise ParserError(f"line {line_number}: incomplete escape")
        code = value[index + 1]
        simple = {"t": "\t", "b": "\b", "n": "\n", "r": "\r", "f": "\f", '"': '"', "\\": "\\"}
        if code in simple:
            result.append(simple[code])
            index += 2
        elif code in "uU":
            size = 4 if code == "u" else 8
            digits = value[index + 2:index + 2 + size]
            if len(digits) != size:
                raise ParserError(f"line {line_number}: incomplete Unicode escape")
            if _HEX.fullmatch(digits) is None:
                if not preserve_invalid_unicode:
                    raise ParserError(f"line {line_number}: invalid Unicode escape")
                # Legacy RDFLib leaves malformed Unicode sequences in literals.
                result.append(value[index:index + 2])
                index += 2
                continue
            try:
                character = chr(int(digits, 16))
                if 0xD800 <= ord(character) <= 0xDFFF:
                    raise ValueError
                result.append(character)
            except (ValueError, OverflowError):
                raise ParserError(f"line {line_number}: invalid Unicode escape")
            index += 2 + size
        else:
            raise ParserError(f"line {line_number}: invalid escape")
    return "".join(result)
