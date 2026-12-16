"""Serializer base class."""

from io import BufferedIOBase, RawIOBase, TextIOBase
import codecs


def _write_all(stream, data, *, fallback=None):
    """Finish a partial write and reject sinks that stop making progress."""
    try:
        written = stream.write(data)
    except TypeError:
        if fallback is None:
            raise
        # The legacy fallback is only for the initial protocol selection.
        data = fallback()
        written = stream.write(data)
    offset, offered = 0, len(data)
    while True:
        if type(written) is not int or not 0 <= written <= offered:
            raise OSError('output stream did not report valid write progress')
        offset += written
        if offset == len(data):
            return
        if not written:
            raise OSError('output stream did not report valid write progress')
        # Bound copies after a short write, even on a large initial payload.
        chunk = data[offset:offset + 8192]
        offered = len(chunk)
        written = stream.write(chunk)


class _IncrementalOutput:
    """Keep one codec state per document without taking ownership of a sink."""

    def __init__(self, stream, encoding, requested):
        self.stream, self.encoding, self.requested = stream, encoding, requested
        self.encoder = None
        self.finished = False

    def _encode(self, text):
        if self.encoder is None:
            self.encoder = codecs.getincrementalencoder(self.encoding)()
        self.finished = False
        return self.encoder.encode(text)

    def write(self, text):
        if self.requested is False:
            _write_all(self.stream, self._encode(text))
        elif self.requested is True:
            _write_all(self.stream, text)
        else:
            # Preserve the direct push API's historical text-first fallback.
            _write_all(self.stream, text, fallback=lambda: self._encode(text))

    def finish(self):
        if self.encoder is not None and not self.finished:
            self.finished = True
            tail = self.encoder.encode('', final=True)
            if tail:
                _write_all(self.stream, tail)


def text_output(stream, encoding=None, requested=None):
    """Select the protocol without probing a possibly side-effecting write."""
    if requested is not None:
        if type(requested) is not bool:
            raise ValueError('text_output must be a boolean or None')
        return requested
    if isinstance(stream, TextIOBase):
        return True
    if isinstance(stream, (BufferedIOBase, RawIOBase)):
        return False
    mode = getattr(stream, 'mode', None)
    if isinstance(mode, str):
        return 'b' not in mode
    return encoding is None


def write_output(stream, value, encoding=None, requested=None):
    use_text = text_output(stream, encoding, requested)
    # Validate explicit codecs even when a text sink is selected.
    payload = value.encode(encoding or 'utf-8')
    _write_all(stream, value if use_text else payload)


class Serializer:
    def __init__(self, store=None):
        self.store = store

    def serialize(self, stream=None, base=None, encoding=None, **kwargs):
        raise NotImplementedError
