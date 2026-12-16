"""Store interfaces and the in-memory RDF store."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
import sqlite3
from os import fsdecode, fspath
from .codec import encode, decode, decode_legacy
from .term import Literal, Node, TripleTerm

_UNMATCHED_CONTEXT = object()
_MISSING_CONTEXT_VIEW = object()


class _ContextViews(dict):
    """Journal graph-view changes alongside SQLite savepoints."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def _remember(self, key):
        journals = getattr(self.owner, '_context_view_undo', ())
        if journals:
            journals[-1].setdefault((id(self), key), (self, key, self.get(key, _MISSING_CONTEXT_VIEW)))

    def __setitem__(self, key, value):
        if self.get(key, _MISSING_CONTEXT_VIEW) is value:
            return
        self._remember(key)
        super().__setitem__(key, value)

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def pop(self, key, default=None):
        self._remember(key)
        return super().pop(key, default)


def _check_removed_context(context):
    # RDFLib checks its set of registered contexts after removing triples.
    # Even an unhashable graph-like selector can therefore remove data before
    # raising TypeError. Set membership also preserves Python 3.14's message.
    return context in set()


def _context_identifier(context):
    if context is None:
        return None
    try:
        identifier = context.identifier
        return identifier if isinstance(identifier, str) else _UNMATCHED_CONTEXT
    except AttributeError:
        if isinstance(context, str):
            return context
        raise RuntimeError('Cannot use that type of object as a Graph context') from None

class Store:
    context_aware = False
    formula_aware = False
    transaction_aware = False
    graph_aware = False

    def _register_context(self, context):
        return None

    def add_graph(self, graph):
        if not self.graph_aware:
            raise Exception('Graph-aware store required')
        self._register_context(graph.identifier)
        if hasattr(self, '_conjunctive_contexts'):
            self._conjunctive_contexts.setdefault(graph.identifier, graph)

    def open(self, configuration=None, create=False):
        return None

    def commit(self):
        return None

    def rollback(self):
        return None

    def destroy(self, configuration):
        return None

    def close(self, commit_pending_transaction=False):
        return None

    def add(self, triple, context, quoted=False):
        raise NotImplementedError

    def addN(self, quads):
        for subject, predicate, obj, context in quads:
            assert context is not None, 'Context associated with %s %s %s is None!' % (subject, predicate, obj)
            native = isinstance(self, (Memory, SQLiteStore))
            identifier = getattr(context, 'identifier', context) if native else context
            self.add((subject, predicate, obj), identifier)
            if native and hasattr(context, 'identifier') and hasattr(self, '_conjunctive_views'):
                self._conjunctive_views[identifier] = context
                self._conjunctive_contexts.setdefault(identifier, context)

    def _forget_context_views(self, context):
        for name in ('_conjunctive_views', '_conjunctive_contexts'):
            getattr(self, name, {}).pop(context, None)

    def remove(self, triple, context=None):
        raise NotImplementedError

    def triples(self, triple_pattern, context=None):
        raise NotImplementedError

    def triples_choices(self, triple, context=None):
        from .graph import Graph
        if isinstance(self, (Memory, SQLiteStore)):
            context = getattr(context, 'identifier', context)
        yield from Graph._choices(triple, lambda pattern: self.triples(pattern, context))

    def __len__(self, context=None):
        raise NotImplementedError


class Memory(Store):
    context_aware = True
    graph_aware = True

    def __init__(self, configuration=None):
        self._conjunctive_views = {}
        self._conjunctive_contexts = {}
        # Keep the first union representation as well as the RDF identity key.
        self._triples: dict[tuple, tuple] = {}
        self._contexts: dict[object, set[tuple]] = defaultdict(set)
        self._known_contexts = {}
        self._sp = defaultdict(set)
        self._po = defaultdict(set)
        # RDFLib retains predicate/object keys even after their last subject is removed.
        self._predicate_objects = {}
        self._os = defaultdict(set)

    def add(self, triple, context=None, quoted=False):
        subject, predicate, obj = triple
        self._register_context(context)
        self._predicate_objects.setdefault((predicate, obj), obj)
        if triple in self._triples:
            self._contexts[context].add(triple)
            return triple
        self._triples[triple] = triple
        self._contexts[context].add(triple)
        self._sp[(subject, predicate)].add(obj)
        self._po[(predicate, obj)].add(subject)
        self._os[(obj, subject)].add(predicate)
        return triple

    def remove(self, triple, context=None):
        original_context = context
        context = _context_identifier(context)
        subject, predicate, obj = triple
        if subject is None or predicate is None or obj is None:
            matches = list(self.triples((subject, predicate, obj), context))
            for item in matches:
                self.remove(item[0], context)
            if triple == (None, None, None):
                _check_removed_context(original_context)
            return
        if context is not None:
            if triple not in self._contexts.get(context, ()):
                return
            self._contexts[context].discard(triple)
            if not self._contexts[context]:
                self._contexts.pop(context, None)
            if any(key is not None and triple in values for key, values in self._contexts.items()):
                return
            if None in self._contexts:
                self._contexts[None].discard(triple)
        else:
            for values in self._contexts.values():
                values.discard(triple)
        if triple in self._triples:
            del self._triples[triple]
            self._sp[(subject, predicate)].discard(obj)
            self._po[(predicate, obj)].discard(subject)
            self._os[(obj, subject)].discard(predicate)

    def triples(self, triple_pattern, context=None):
        subject, predicate, obj = triple_pattern
        # ``None`` is the store-level union query. Graph instances always pass
        # a concrete context identifier, including their default graph.
        available = self._triples if context is None else self._contexts.get(context, ())
        if subject is not None and predicate is not None and obj is not None:
            candidates = (triple_pattern,) if triple_pattern in available else ()
        elif subject is not None and predicate is not None:
            candidates = ((subject, predicate, item) for item in self._sp.get((subject, predicate), ()) if (subject, predicate, item) in available)
        elif predicate is not None and obj is not None:
            candidates = ((item, predicate, obj) for item in self._po.get((predicate, obj), ()) if (item, predicate, obj) in available)
        elif subject is not None and obj is not None:
            candidates = ((subject, item, obj) for item in self._os.get((obj, subject), ()) if (subject, item, obj) in available)
        elif subject is not None:
            # RDFLib's subject index uses the union's first object spelling,
            # even when the selected context stored an equivalent spelling.
            matching = (self._triples[triple] for triple in available if triple[0] == subject)
            candidates = ((subject, p, o) for _, p, o in matching)
        elif obj is not None:
            candidates = ((s, p, obj) for s, p, o in available if o == obj)
        else:
            candidates = available
        # Snapshot only the selected candidates so removal during iteration
        # retains RDFLib's observable iterator behavior.
        candidates = tuple(candidates)
        for triple in candidates:
            if all(value is None or value == actual for value, actual in zip(triple_pattern, triple)):
                if subject is None and predicate is not None and obj is None:
                    triple = (triple[0], predicate, self._predicate_objects[(predicate, triple[2])])
                yield triple, (context,) if context is not None else ()

    def contexts(self, triple=None):
        for context in self._known_contexts:
            if triple is None or triple == (None, None, None) or triple in self._contexts.get(context, ()):
                yield context

    def _register_context(self, context):
        if context is not None:
            self._known_contexts[context] = None

    def __len__(self, context=None):
        return len(self._triples if context is None else self._contexts.get(context, ()))

    def remove_context(self, context):
        self.remove((None, None, None), context)
        self._contexts.pop(context, None)
        self._known_contexts.pop(context, None)
        self._forget_context_views(context)


class SQLiteStore(Store):
    """Small disk-backed RDF store using SQLite and indexed term blobs.

    The store keeps one row per ``(triple, context)``. Terms use versioned JSON
    storage representations; queries still
    use SQLite's indexed byte columns and do not materialize the dataset.
    """

    context_aware = True
    graph_aware = True

    def open(self, configuration, create=False):
        from pathlib import Path
        requested = fsdecode(fspath(configuration))
        same = requested == self.path or (requested != ':memory:' and self.path != ':memory:'
                                         and Path(requested).resolve() == Path(self.path).resolve())
        if not self._closed:
            if not same:
                raise RuntimeError('close the SQLite store before changing its configuration')
            return 1
        if requested != ':memory:' and not create and not Path(requested).is_file():
            return -1
        # Initialize separately: a failed open leaves this closed store's
        # configuration and its callers' graph views intact.
        if requested != ':memory:' and Path(requested).is_file():
            # Inspect before initialization changes journal mode or creates tables.
            uri = Path(requested).resolve().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(uri, uri=True)) as probe:
                columns = {row[1] for row in probe.execute('PRAGMA table_info(triples)')}
                tables = list(probe.execute("SELECT name FROM sqlite_master WHERE type='table'"))
                if columns != {'s', 'p', 'o', 'context'} and not (create and not tables):
                    raise ValueError('unrecognized RDF storage schema')
        replacement = type(self)(requested)
        self.__dict__.update(replacement.__dict__)
        for name in ('_conjunctive_views', '_conjunctive_contexts'):
            getattr(self, name).clear()
            getattr(self, name).owner = self
        return 1

    def commit(self):
        if self._transaction_depth:
            raise RuntimeError('cannot commit inside an active transaction context')
        self._connection.commit()

    def rollback(self):
        self._check_transaction()
        if self._transaction_depth:
            name = f'rdfcore_batch_{self._transaction_depth - 1}'
            self._connection.execute(f'ROLLBACK TO SAVEPOINT {name}')
            undo = self._context_view_undo[-1]
            for cache, context, view in reversed(tuple(undo.values())):
                if view is _MISSING_CONTEXT_VIEW:
                    dict.pop(cache, context, None)
                else:
                    dict.__setitem__(cache, context, view)
            undo.clear()
            self._has_lexical_forms = self._lexical_undo[-1]
        else:
            self._connection.rollback()

    def destroy(self, configuration):
        raise NotImplementedError('SQLiteStore destruction is unsupported; close the store before removing its file explicitly')

    def __init__(self, path=":memory:"):
        self._conjunctive_views = _ContextViews(self)
        self._conjunctive_contexts = _ContextViews(self)
        self.path = fsdecode(fspath(path))
        self._transaction_depth = 0
        self._transaction_aborted = False
        self._connection = sqlite3.connect(self.path)
        self._closed = False
        try:
            self._initialize()
        except BaseException:
            self._connection.close()
            self._closed = True
            raise

    def _initialize(self):
        version = self._connection.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            self._connection.close()
            raise ValueError(f'unsupported RDF storage version: {version}')
        tables = {row[0] for row in self._connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if tables or version == 1:
            columns = {row[1] for row in self._connection.execute('PRAGMA table_info(triples)')}
            if columns != {'s', 'p', 'o', 'context'}:
                raise ValueError('unrecognized RDF storage schema')
        self._connection.execute('BEGIN IMMEDIATE')
        try:
            self._initialize_schema(version)
            self._connection.commit()
        except BaseException:
            self._connection.rollback()
            raise
        self._connection.execute('PRAGMA journal_mode=WAL')

    def _initialize_schema(self, version):
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS triples ("
            "s BLOB NOT NULL, p BLOB NOT NULL, o BLOB NOT NULL, "
            "context BLOB NOT NULL, PRIMARY KEY (s, p, o, context))"
        )
        self._connection.execute("CREATE INDEX IF NOT EXISTS triples_spo ON triples (s, p, o)")
        self._connection.execute("CREATE INDEX IF NOT EXISTS triples_pos ON triples (p, o, s)")
        self._connection.execute("CREATE INDEX IF NOT EXISTS triples_osp ON triples (o, s, p)")
        self._connection.execute("CREATE INDEX IF NOT EXISTS triples_context ON triples (context)")
        # Optional spelling/diagnostic metadata leaves the identity codec and
        # indexes unchanged. Lost metadata in older databases is unrecoverable.
        self._connection.execute('CREATE TABLE IF NOT EXISTS lexical_forms ('
            's BLOB, p BLOB, o BLOB, context BLOB, lex_s BLOB, lex_p BLOB, lex_o BLOB, '
            'PRIMARY KEY(s,p,o,context))')
        initialize_predicate_objects = not self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='predicate_objects'").fetchone()
        self._connection.execute('CREATE TABLE IF NOT EXISTS predicate_objects ('
            'p BLOB, o BLOB, lex_o BLOB NOT NULL, PRIMARY KEY(p,o))')
        self._has_lexical_forms = bool(self._connection.execute('SELECT 1 FROM lexical_forms LIMIT 1').fetchone())
        if version == 0:
            self._connection.execute('CREATE TEMP TABLE migrated (s BLOB, p BLOB, o BLOB, context BLOB, PRIMARY KEY(s,p,o,context))')
            for row in self._connection.execute('SELECT s,p,o,context FROM triples'):
                terms = tuple(decode_legacy(value) for value in row)
                values = tuple(encode(value) for value in terms)
                self._remember_lexical_forms(terms[:3], values, table='migrated')
                self._connection.execute('INSERT OR IGNORE INTO migrated VALUES (?,?,?,?)',
                                         values)
            self._connection.execute('DELETE FROM triples')
            self._connection.execute('INSERT INTO triples SELECT * FROM migrated')
            self._connection.execute('DROP TABLE migrated')
            self._connection.execute('PRAGMA user_version=1')
        if initialize_predicate_objects:
            self._connection.execute(
                'INSERT OR IGNORE INTO predicate_objects '
                'SELECT t.p,t.o,COALESCE(f.lex_o,t.o) FROM triples AS t '
                'LEFT JOIN lexical_forms AS f ON f.s=t.s AND f.p=t.p AND f.o=t.o AND f.context=? '
                'ORDER BY t.rowid', (self._encode(None),))
        self._connection.execute('CREATE TABLE IF NOT EXISTS graph_contexts (context BLOB NOT NULL PRIMARY KEY)')
        self._connection.execute('INSERT OR IGNORE INTO graph_contexts SELECT DISTINCT context FROM triples')

    @staticmethod
    def _encode(value):
        return sqlite3.Binary(encode(value))

    @staticmethod
    def _decode(value):
        return decode(value)

    def _commit_if_needed(self):
        if not self._transaction_depth:
            self._connection.commit()

    def _remember_lexical_forms(self, triple, values, *, table='triples'):
        if len(triple) == 3:
            self._connection.execute(
                'INSERT OR IGNORE INTO predicate_objects VALUES (?,?,?)',
                (values[1], values[2], encode(triple[2], canonical=False, preserve_diagnostics=True)))
        def needs_metadata(term):
            if isinstance(term, Literal):
                return (bool(term.language and term.language != term.language.lower())
                        or (term.datatype is not None
                            and term.ill_typed != decode(encode(term)).ill_typed))
            return isinstance(term, TripleTerm) and any(needs_metadata(item) for item in term)
        if len(triple) != 3 or not any(needs_metadata(term) for term in triple):
            return
        display = tuple(encode(term, canonical=False, preserve_diagnostics=True) for term in triple)
        none = self._encode(None)
        scopes = [values[3]] if values[3] == none else [values[3], none]
        for scope in scopes:
            selected = '' if scope == none else ' AND context=?'
            query_values = values[:3] if scope == none else (*values[:3], scope)
            self._connection.execute(
                'INSERT OR IGNORE INTO lexical_forms SELECT ?,?,?,?,?,?,? WHERE NOT EXISTS ('
                f'SELECT 1 FROM {table} WHERE s=? AND p=? AND o=?{selected})',
                (*values[:3], scope, *display, *query_values))
        self._has_lexical_forms = True

    def _prune_lexical_forms(self, pattern, context):
        if not self._has_lexical_forms:
            self._has_lexical_forms = bool(self._connection.execute('SELECT 1 FROM lexical_forms LIMIT 1').fetchone())
            if not self._has_lexical_forms:
                return
        clauses, values = [], []
        for column, term in zip(('s', 'p', 'o'), pattern):
            if term is not None:
                clauses.append(f'lexical_forms.{column}=?')
                values.append(self._encode(term))
        none = self._encode(None)
        if context is not None:
            clauses.append('lexical_forms.context IN (?,?)')
            values.extend((self._encode(context), none))
        where = ' AND '.join(clauses) or '1'
        self._connection.execute(
            f'DELETE FROM lexical_forms WHERE ({where}) AND NOT EXISTS ('
            'SELECT 1 FROM triples AS t WHERE t.s=lexical_forms.s AND t.p=lexical_forms.p '
            'AND t.o=lexical_forms.o AND (lexical_forms.context=? OR t.context=lexical_forms.context))',
            (*values, none))

    def _check_transaction(self):
        if self._transaction_depth and (self._transaction_aborted or not self._connection.in_transaction):
            self._transaction_aborted = True
            raise RuntimeError('active transaction was rolled back by SQLite')

    @contextmanager
    def transaction(self):
        """Atomically apply a group of writes, with nested savepoints."""
        self._check_transaction()
        name = f'rdfcore_batch_{self._transaction_depth}'
        self._connection.execute(f'SAVEPOINT {name}')
        self._transaction_depth += 1
        if not hasattr(self, '_context_view_undo'):
            self._context_view_undo = []
            self._lexical_undo = []
        self._lexical_undo.append(self._has_lexical_forms)
        undo = {}
        self._context_view_undo.append(undo)
        try:
            yield self
            self._check_transaction()
            self._connection.execute(f'RELEASE SAVEPOINT {name}')
        except BaseException:
            try:
                if not self._connection.in_transaction:
                    self._transaction_aborted = True
                elif self._transaction_aborted:
                    self._connection.rollback()
                else:
                    self._connection.execute(f'ROLLBACK TO SAVEPOINT {name}')
                    self._connection.execute(f'RELEASE SAVEPOINT {name}')
            finally:
                self._has_lexical_forms = self._lexical_undo[-1]
                for cache, context, view in reversed(tuple(undo.values())):
                    if view is _MISSING_CONTEXT_VIEW:
                        dict.pop(cache, context, None)
                    else:
                        dict.__setitem__(cache, context, view)
            raise
        else:
            if len(self._context_view_undo) > 1:
                parent = self._context_view_undo[-2]
                for key, original in undo.items():
                    parent.setdefault(key, original)
        finally:
            self._lexical_undo.pop()
            self._context_view_undo.pop()
            self._transaction_depth -= 1
            if not self._transaction_depth:
                self._transaction_aborted = False

    def add_many(self, triples, context=None):
        """Insert an iterable atomically; return the number of input triples."""
        count = 0
        with self.transaction():
            if getattr(self.add, '__func__', None) is not SQLiteStore.add:
                # Preserve extensions which override or replace single writes.
                for triple in triples:
                    self.add(triple, context)
                    count += 1
            else:
                def records():
                    nonlocal count
                    for triple in triples:
                        terms = tuple(triple)
                        values = tuple(self._encode(item) for item in (*terms, context))
                        self._remember_lexical_forms(terms, values)
                        yield values
                        # executemany inserted the yielded row before resuming.
                        # Register before advancing caller code: its generator
                        # may inspect or remove the context between records.
                        self._register_context(context, commit=False)
                        count += 1

                self._connection.executemany(
                    'INSERT OR IGNORE INTO triples VALUES (?, ?, ?, ?)', records()
                )
        return count

    def add(self, triple, context=None, quoted=False):
        # A caught single-write failure must not leave spelling metadata behind.
        with self.transaction():
            terms = tuple(triple)
            values = tuple(self._encode(item) for item in (*terms, context))
            self._remember_lexical_forms(terms, values)
            self._connection.execute("INSERT OR IGNORE INTO triples VALUES (?, ?, ?, ?)", values)
            self._register_context(context, commit=False)
        return triple

    def _register_context(self, context, *, commit=True):
        self._check_transaction()
        if context is not None:
            self._connection.execute('INSERT OR IGNORE INTO graph_contexts VALUES (?)', (self._encode(context),))
            if commit:
                self._commit_if_needed()

    def remove(self, triple, context=None):
        self._check_transaction()
        original_context = context
        context = _context_identifier(context)
        pattern = tuple(triple)
        if len(pattern) != 3:
            raise ValueError("triple pattern must contain three elements")
        if context is not None and not isinstance(context, Node):
            if pattern == (None, None, None):
                _check_removed_context(original_context)
            return
        if any(value is not None and (type(value) is str or isinstance(value, (bool, int, float)))
               for value in pattern):
            return
        clauses, values = [], []
        for column, value in zip(("s", "p", "o"), pattern):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(self._encode(value))
        with self.transaction():
            if context is not None:
                # A None-context row represents the union-only copy, not another
                # asserted graph. Remove it when the selected graph was the last
                # asserted occurrence. Keep unrelated union-only rows unchanged.
                selected = self._encode(context)
                none = self._encode(None)
                match = ' AND '.join(clauses) or '1'
                same_selected = 'selected.s=triples.s AND selected.p=triples.p AND selected.o=triples.o'
                same_other = 'other.s=triples.s AND other.p=triples.p AND other.o=triples.o'
                self._connection.execute(
                    f'DELETE FROM triples WHERE context=? AND ({match}) '
                    f'AND EXISTS (SELECT 1 FROM triples AS selected WHERE {same_selected} AND selected.context=?) '
                    f'AND NOT EXISTS (SELECT 1 FROM triples AS other WHERE {same_other} AND other.context NOT IN (?,?))',
                    [none, *values, selected, none, selected])
                clauses.append("context = ?")
                values.append(self._encode(context))
            where = " AND ".join(clauses) or "1"
            self._connection.execute(f"DELETE FROM triples WHERE {where}", values)
            self._prune_lexical_forms(pattern, context)
        if pattern == (None, None, None):
            _check_removed_context(original_context)

    def triples(self, triple_pattern, context=None):
        if len(triple_pattern) != 3:
            raise ValueError("triple pattern must contain three elements")
        if any(value is not None and (type(value) is str or isinstance(value, (bool, int, float)))
               for value in triple_pattern):
            return
        clauses, values = [], []
        for column, value in zip(("s", "p", "o"), triple_pattern):
            if value is not None:
                clauses.append(f"t.{column} = ?")
                values.append(self._encode(value))
        if context is not None:
            clauses.append("t.context = ?")
            values.append(self._encode(context))
        where = " AND ".join(clauses) or "1"
        columns = "t.s, t.p, t.o, t.context" if context is not None else "t.s, t.p, t.o"
        # Join in the same read statement: another connection may have added
        # spelling metadata since this store was opened.
        predicate_scan = (triple_pattern[0] is None and triple_pattern[1] is not None
                          and triple_pattern[2] is None)
        object_display = ('COALESCE((SELECT i.lex_o FROM predicate_objects AS i '
                          'WHERE i.p=t.p AND i.o=t.o),f.lex_o)' if predicate_scan else 'f.lex_o')
        columns += ', f.lex_s, f.lex_p, ' + object_display
        join = ' LEFT JOIN lexical_forms AS f ON f.s=t.s AND f.p=t.p AND f.o=t.o AND f.context=?'
        if context is None:
            # Deduplicate the indexed identity columns first. DISTINCT over
            # the joined spellings would require a dataset-sized temp B-tree.
            query = f'SELECT {columns} FROM (SELECT DISTINCT t.s, t.p, t.o FROM triples AS t WHERE {where}) AS t{join}'
            values.append(self._encode(None))
        else:
            query = f"SELECT {columns} FROM triples AS t{join} WHERE {where}"
            # RDFLib's selective queries use global term indexes; a fully
            # unbound context scan retains that context's first spelling/state.
            metadata_context = None if any(term is not None for term in triple_pattern) else context
            values.insert(0, self._encode(metadata_context))
        cursor = self._connection.execute(query, values)
        for row in cursor:
            subject, predicate, obj = row[:3]
            encoded = (subject, predicate, obj)
            offset = 4 if context is not None else 3
            encoded = tuple(display if display is not None else value for value, display in zip(encoded, row[offset:]))
            decoded = tuple(term if term is not None else self._decode(value)
                            for term, value in zip(triple_pattern, encoded))
            yield decoded, (self._decode(row[3]),) if context is not None else ()

    def contexts(self, triple=None):
        if triple is None or triple == (None, None, None):
            cursor = self._connection.execute("SELECT context FROM graph_contexts")
        else:
            encoded = [self._encode(value) for value in triple]
            cursor = self._connection.execute(
                "SELECT DISTINCT context FROM triples WHERE s = ? AND p = ? AND o = ?", encoded
            )
        for (context,) in cursor:
            decoded = self._decode(context)
            if decoded is not None:
                yield decoded

    def __len__(self, context=None):
        if context is None:
            return self._connection.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM triples GROUP BY s, p, o)"
            ).fetchone()[0]
        encoded = self._encode(context)
        return self._connection.execute("SELECT COUNT(*) FROM triples WHERE context = ?", (encoded,)).fetchone()[0]

    def remove_context(self, context):
        with self.transaction():
            self.remove((None, None, None), context)
            self._connection.execute("DELETE FROM graph_contexts WHERE context = ?", (self._encode(context),))
        self._forget_context_views(context)

    def close(self, commit_pending_transaction=False):
        if self._transaction_depth:
            raise RuntimeError('cannot close store inside an active transaction')
        if self._closed:
            return self
        self._connection.commit()
        self._connection.close()
        self._closed = True
