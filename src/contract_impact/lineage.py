"""Column lineage over compiled SQL (R6-R9, KTD12): our own scope walk over sqlglot's qualified AST.

`analyze_sql` turns one compiled query into a NodeLineage: its output column names and, per output column, the
columns of the node's immediate relations it is computed from (direct or indirect), plus the references that decide
which rows it outputs. A reference is "relation.column" (a model by name, a source as "source_name.table"), and
"relation.#rows" is the pseudo column "the row set of that relation". The rules are the ones in
`tests/expected/README.md` and `docs/supported-sql.md`; `sqlglot.lineage` is not used because it follows projections
only.

A node that cannot be resolved gets a stable reason code and never an error message from the parser or the
optimizer (R9, R15). Even then it keeps the output column names of its outermost projection when they can be told
(KTD12), so a star over it can still be expanded downstream.
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import build_scope, traverse_scope

DIRECT, INDIRECT = "direct", "indirect"
RANK = {DIRECT: 2, INDIRECT: 1}
ROWS = "#rows"

PARSE_ERROR = "parse_error"
NOT_A_QUERY = "not_a_query"
UNKNOWN_RELATION = "unknown_relation"
UNEXPANDABLE_STAR = "unexpandable_star"
AMBIGUOUS_COLUMN = "ambiguous_column"
UNKNOWN_COLUMN = "unknown_column"
UNSUPPORTED_CONSTRUCT = "unsupported_construct"
UPSTREAM_COLUMNS_UNKNOWN = "upstream_columns_unknown"
# The arguments of a select and of a set operation the walk reads; any other non-empty argument (QUALIFY, INTO, ...)
# would be silently ignored, so it makes the node unresolved instead.
# Every kind of syntax node that can name a column, a relation or a row is classified (tests/test_lineage_semantics.py
# checks that sqlglot has none unclassified): handled by the walk, inert (names and parameters, no reference), or rejected
# (the walk does not understand it, so a node holding one is unresolved).
HANDLED_KINDS = {"Column", "Dot", "Bracket", "Struct", "Star", "Subquery", "SubqueryPredicate", "DerivedTable", "Query", "Table",
                 "Unnest"}
INERT_KINDS = {"Identifier", "Var", "TableAlias", "Placeholder", "Parameter", "SessionParameter", "DataTypeParam", "WeekStart"}
REJECTED_KINDS = {"TableColumn", "Pseudocolumn", "PositionalColumn", "Columns", "DynamicIdentifier", "ObjectIdentifier",
                  "TableArgument", "TableFromRows", "TableSample", "Lateral", "Values", "Lambda", "Command", "StarMap",
                  "GenerateTable", "JSONTable", "XMLTable", "UnpivotColumns"}
SELECT_ARGS = {"expressions", "from_", "joins", "where", "group", "having", "order", "limit", "offset", "distinct",
               "with_", "windows", "locks"}
GROUP_ARGS = {"expressions", "rollup", "cube", "grouping_sets"}
SET_OPERATION_ARGS = {"this", "expression", "distinct", "order", "limit", "offset", "with_"}
CODES = (PARSE_ERROR, NOT_A_QUERY, UNKNOWN_RELATION, UNEXPANDABLE_STAR, AMBIGUOUS_COLUMN, UNKNOWN_COLUMN,
         UNSUPPORTED_CONSTRUCT)


class Unresolved(Exception):
    """One node cannot be resolved; carries the stable code only."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class NodeLineage:
    """The result for one node. `columns` is None when even the names are unknown."""

    def __init__(self, columns, edges, rows, relations, unresolved=None, assumptions=()):
        self.assumptions = list(assumptions)  # left joins whose right side nothing reads: at most one match is assumed
        self.columns = columns
        self.edges = edges            # {column: {reference: kind}}
        self.rows = rows              # {reference}
        self.relations = relations    # relation names (models, sources) the parse tree reads, or None
        self.unresolved = unresolved  # a code, or None

    def compact(self):
        """The shape of tests/expected/lineage.json: sorted lists, `~` marking an indirect reference."""
        edges = {c: sorted(("~" if kind == INDIRECT else "") + ref for ref, kind in refs.items())
                 for c, refs in self.edges.items()}
        return {"columns": list(self.columns), "edges": edges, "rows": sorted(self.rows), "assumptions": self.assumptions}


def merge(target, ref, kind):
    """Add a reference with its kind; the best kind wins (direct over indirect)."""
    if RANK[kind] > RANK.get(target.get(ref), 0):
        target[ref] = kind


class Result:
    """What a scope (a select, a CTE, a derived table, a set operation) computes."""

    def __init__(self, columns, edges, rows):
        self.columns, self.edges, self.rows = columns, edges, rows

    def key(self):
        return (tuple(self.columns), tuple(sorted((c, tuple(sorted(e.items()))) for c, e in self.edges.items())),
                tuple(sorted(self.rows)))


class Source:
    """An alias in a FROM clause: a leaf relation (a model or a source) or a derived scope."""

    def __init__(self, leaf=None, is_model=False, result=None):
        self.leaf, self.is_model, self.result = leaf, is_model, result


class Walker:
    def __init__(self, resolve_leaf):
        self.resolve_leaf = resolve_leaf    # (schema, name) -> (relation name, is_model); raises Unresolved
        self.cache = {}
        self.pending = {}                   # id(anchor expression) -> provisional Result (recursive CTEs)
        self.iterating = 0
        self.escapes = {}                   # id(scope) -> aliases of enclosing scopes its columns read (correlation)
        self.visited = set()                # ids of the column and window-name references the walk has read
        self.exempt = {}                    # id of a reference that cannot matter -> the reason (completeness guard)
        self.walked = {}                    # id(scope) -> scope, for every select and set operation the walk completed
        self.assumed = {}                   # (id(scope), alias) -> the assumption entry of a left join nothing reads

    # -- scopes ---------------------------------------------------------------------------------------------

    def walk(self, scope):
        key = id(scope)
        if key in self.cache:
            return self.cache[key]
        expression = scope.expression
        if isinstance(expression, (exp.Intersect, exp.Except)):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        result = self.walk_set_operation(scope) if isinstance(expression, exp.SetOperation) else self.walk_select(scope)
        if not self.iterating:
            self.cache[key] = result
        return result

    def walk_set_operation(self, scope):
        check_args(scope.expression, SET_OPERATION_ARGS)
        check_limits(scope.expression)
        self.walked[id(scope)] = scope
        left, right = scope.set_operation_scopes
        names = scope.outer_columns or None
        anchor = id(left.expression)
        base = self.walk(left)
        # sqlglot binds a recursive reference to a scope over the base branch; it is replaced by the result so far
        recursive = any(id(getattr(s, "expression", None)) == anchor for s in right.sources.values())
        if not recursive:
            return self.union(scope, base, self.walk(right), names)
        self.iterating += 1
        try:
            columns = list(names or base.columns)
            self.pending[anchor] = Result(columns, {c: {} for c in columns}, set())
            while True:
                previous = self.pending[anchor]
                combined = self.union(scope, base, self.walk(right), names)
                self.pending[anchor] = combined
                if combined.key() == previous.key():
                    return combined
        finally:
            self.iterating -= 1
            self.pending.pop(anchor, None)

    def union(self, scope, left, right, names):
        columns = list(names or left.columns)
        if len(left.columns) != len(right.columns) or len(columns) != len(left.columns):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        edges = {}
        for index, name in enumerate(columns):
            edges[name] = {}
            for branch in (left, right):
                for ref, kind in branch.edges[branch.columns[index]].items():
                    merge(edges[name], ref, kind)
        rows = set(left.rows) | set(right.rows)
        if scope.expression.args.get("distinct"):
            for refs in edges.values():
                rows |= set(refs)
        rows |= self.ordered_columns(scope.expression, columns, edges)
        return Result(columns, edges, rows)

    def ordered_columns(self, expression, columns, edges):
        """ORDER BY on a set operation decides which rows survive a LIMIT or OFFSET: the ordered output columns."""
        order = expression.args.get("order")
        if order is None:
            return set()
        if not (expression.args.get("limit") or expression.args.get("offset")):
            self.exempt_all(order, "an ORDER BY without LIMIT or OFFSET changes neither values nor rows")
            return set()
        rows = set()
        for item in order.expressions:
            target = item.this
            if isinstance(target, exp.Literal) and not target.is_string and 1 <= int(target.this) <= len(columns):
                name = columns[int(target.this) - 1]
            elif isinstance(target, exp.Column) and not target.table and target.name in edges:
                name = target.name
                self.visited.add(id(target))
            else:
                raise Unresolved(UNSUPPORTED_CONSTRUCT)
            rows |= set(edges[name])
        return rows

    def exempt_all(self, node, reason):
        """Record that the references below `node` cannot matter, and why (the completeness guard accepts them)."""
        for item in node.walk():
            if isinstance(item, (exp.Column, exp.Window, exp.Query)):
                self.exempt[id(item)] = reason

    def check_complete(self):
        """A resolved node has read every column reference in its SQL (and followed every window name): one the walk
        never visited, and that no stated reason exempts, makes the node unresolved instead of silently incomplete."""
        walked = {id(scope.expression) for scope in self.walked.values()}
        for scope in self.walked.values():
            references, queries = own_nodes(scope.expression)
            for item in references:
                if id(item) not in self.visited and id(item) not in self.exempt:
                    raise Unresolved(UNSUPPORTED_CONSTRUCT)
            for query in queries:
                inner = query.this if isinstance(query, exp.Subquery) else query
                if not ({id(query), id(inner)} & (walked | set(self.exempt))) and not isinstance(query.parent, exp.CTE):
                    raise Unresolved(UNSUPPORTED_CONSTRUCT)

    # -- one select -----------------------------------------------------------------------------------------

    def walk_select(self, scope):
        select = scope.expression
        if not isinstance(select, exp.Select):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        check_args(select, SELECT_ARGS)
        check_limits(select)
        self.walked[id(scope)] = scope
        context = SelectContext(self, scope)
        context.check_constructs()
        rows = context.row_dependencies()
        columns, edges = [], {}
        for index, projection in enumerate(select.expressions):
            name = projection.alias_or_name or f"_col_{index}"
            refs, touched = context.collect(projection, DIRECT, projection=True)
            for alias in sorted(touched & set(context.left_joins)):
                for ref, kind in context.left_side_extras(alias).items():
                    merge(refs, ref, kind)
            columns.append(name)
            edges[name] = refs
        context.exempt_what_cannot_matter()
        context.record_assumptions()
        return Result(columns, edges, rows)

    def source_for(self, scope, alias):
        """The Source an alias denotes in this scope or the nearest enclosing one (a correlated reference)."""
        current = scope
        while current is not None:
            found = current.sources.get(alias)
            if found is not None:
                return self.build_source(found)
            current = current.parent
        raise Unresolved(UNKNOWN_COLUMN)

    def build_source(self, found):
        if isinstance(found, exp.Table):
            relation, is_model = self.resolve_leaf(found.db, found.name)
            return Source(leaf=relation, is_model=is_model)
        anchor = id(found.expression)
        if anchor in self.pending:
            return Source(result=self.pending[anchor])
        return Source(result=self.walk(found))


def own_nodes(expression):
    """(references, nested queries) of one select or set operation itself. References are its column references and
    window-name references; a reference of a kind the walk does not understand raises Unresolved. Nested queries
    (subqueries, derived tables, CTEs) are not entered: each is checked as a scope of its own, and each must have been
    walked or be exempt. Named-window definitions are excluded; they are read when a window uses them."""
    in_windows = {id(n) for w in (expression.args.get("windows") or []) for n in w.walk()}
    stack = list(expression.iter_expressions())
    references, queries = [], []
    while stack:
        node = stack.pop()
        if id(node) in in_windows:
            continue
        if isinstance(node, exp.Query):
            queries.append(node)
            continue
        kind = type(node).__name__
        if kind in REJECTED_KINDS or (kind == "Star" and not isinstance(node.parent, (exp.Count, exp.Dot))):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        if isinstance(node, exp.Column) or (isinstance(node, exp.Window) and node.args.get("alias") is not None):
            references.append(node)
        stack.extend(node.iter_expressions())
    return references, queries


def check_limits(expression):
    """LIMIT, OFFSET and FETCH decide which rows survive: only a literal, a parameter or arithmetic on them is read."""
    for key in ("limit", "offset"):
        node = expression.args.get(key)
        if node is not None and any(isinstance(n, (exp.Column, exp.Query)) for n in node.walk()):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)


def check_args(expression, allowed):
    """Unresolved(unsupported_construct) when the expression carries an argument the walk does not read."""
    if any(value and key not in allowed for key, value in expression.args.items()):
        raise Unresolved(UNSUPPORTED_CONSTRUCT)


class SelectContext:
    """The state of one select while its references are collected."""

    def __init__(self, walker, scope):
        self.walker, self.scope = walker, scope
        self.select = scope.expression
        self.sources = {}
        self.subqueries = {id(s.expression): s for s in scope.subquery_scopes}
        self.left_joins = {}
        self.inner_joins = []
        self.windows = {w.this.name: w for w in self.select.args.get("windows") or []}
        self.read_left = set()              # left joins whose condition is attached to some column or row dependency
        self.row_joins = set()              # left joins whose condition is a row dependency of the node
        self.recording_rows = False
        for join in self.select.args.get("joins") or []:
            alias = join.this.alias_or_name
            side = (join.args.get("side") or "").upper()
            if side == "LEFT":
                self.left_joins[alias] = join
            elif side in ("", "FULL"):
                self.inner_joins.append(join)
            else:
                raise Unresolved(UNSUPPORTED_CONSTRUCT)
        self.aliases = self.from_aliases()

    def from_aliases(self):
        select = self.select
        source = select.args.get("from_")
        found = [source.this.alias_or_name] if source else []
        found += [join.this.alias_or_name for join in select.args.get("joins") or []]
        return found

    def check_constructs(self):
        select = self.select
        parts = [select.args["from_"].this] if select.args.get("from_") else []
        parts += [join.this for join in select.args.get("joins") or []]
        if not all(isinstance(part, (exp.Table, exp.Subquery)) for part in parts):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        if any(part.args.get("pivots") for part in parts):
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        for join in select.args.get("joins") or []:
            if join.args.get("using") is not None:
                raise Unresolved(UNSUPPORTED_CONSTRUCT)

    def source(self, alias):
        if alias not in self.sources:
            self.sources[alias] = self.walker.source_for(self.scope, alias)
        return self.sources[alias]

    # -- row-level dependencies -----------------------------------------------------------------------------

    def inherited(self, alias):
        """The row-level dependencies reading this alias brings in: the pseudo column of a model, or the rows of a scope."""
        source = self.source(alias)
        if source.leaf is not None:
            return {f"{source.leaf}.{ROWS}"} if source.is_model else set()
        return set(source.result.rows)

    def row_dependencies(self):
        select = self.select
        rows = set()
        for alias in self.aliases:
            if alias not in self.left_joins:
                rows |= self.inherited(alias)
        for join in self.inner_joins:
            if join.args.get("on") is not None:
                self.add_rows(rows, join.args["on"])
        for clause in ("where", "having"):
            node = select.args.get(clause)
            if node is not None:
                self.add_rows(rows, node.this)
        group = select.args.get("group")
        if group is not None:
            if any(value and key not in GROUP_ARGS for key, value in group.args.items()):
                raise Unresolved(UNSUPPORTED_CONSTRUCT)
            for item in group.expressions:
                self.add_rows(rows, self.positional(item))
        distinct = select.args.get("distinct")
        if distinct is not None:
            on = distinct.args.get("on")
            for item in on.expressions if on is not None else select.expressions:
                self.add_rows(rows, self.positional(item))
        order = select.args.get("order")
        if order is not None and (distinct is not None and distinct.args.get("on") is not None
                                  or select.args.get("limit") is not None or select.args.get("offset") is not None):
            for item in order.expressions:
                self.add_rows(rows, self.positional(item.this))
        return rows

    def add_rows(self, rows, node):
        """The references of a row-level clause. A clause that reads the right side of a left join sees only the rows
        the join condition matched, so that join's condition and its right side's rows decide the node's rows too."""
        refs, touched = self.collect(node, INDIRECT)
        rows |= set(refs)
        self.recording_rows = True
        try:
            for alias in sorted(touched & set(self.left_joins)):
                rows |= set(self.left_side_extras(alias))
        finally:
            self.recording_rows = False

    def record_assumptions(self):
        """A left join keeps every left row but repeats it once per right-side match. At most one match is assumed (row
        multiplication is not modelled, plan KTD12), so the node's row set is taken not to depend on the join unless a row
        clause reads its right side. Every join where that assumption was made is listed: its right alias, whether a
        projection column reads the right side (`read`), the relations on the right and the key columns on both sides."""
        for alias, join in self.left_joins.items():
            on = join.args.get("on")
            if alias in self.row_joins or on is None:
                continue
            columns = [c for c in on.find_all(exp.Column) if self.is_own(c, on)]
            seen = {id(c) for c in columns} & self.walker.visited
            keys = {"left": set(), "right": set()}
            for column in columns:
                refs, _ = self.collect(column, INDIRECT)
                keys["right" if column.table == alias else "left"].update(refs)
            for column in columns:       # computing the keys is not reading the join: the guard's exemption stands
                if id(column) not in seen:
                    self.walker.visited.discard(id(column))
            right = sorted(keys["right"])
            self.walker.assumed[(id(self.scope), alias)] = {
                "right": alias, "read": alias in self.read_left, "relations": self.right_relations(alias),
                "left_keys": sorted(keys["left"]), "right_keys": right}

    def right_relations(self, alias):
        """The relations a left join's right side reads: the leaf relation itself, or what its derived scope is built from."""
        source = self.source(alias)
        if source.leaf is not None:
            return [source.leaf]
        refs = set(source.result.rows)
        for edge in source.result.edges.values():
            refs |= set(edge)
        return sorted({ref.rsplit(".", 1)[0] for ref in refs})

    @staticmethod
    def is_own(column, root):
        """Whether the column belongs to `root` itself rather than to a query nested in it."""
        node = column.parent
        while node is not None and node is not root:
            if isinstance(node, exp.Query):
                return False
            node = node.parent
        return True

    def exempt_what_cannot_matter(self):
        """References the walk did not read because SQL semantics says they cannot matter, each with its reason."""
        select, walker = self.select, self.walker
        order = select.args.get("order")
        distinct = select.args.get("distinct")
        if order is not None and not (distinct is not None and distinct.args.get("on") is not None
                                      or select.args.get("limit") is not None or select.args.get("offset") is not None):
            walker.exempt_all(order, "an ORDER BY without DISTINCT ON, LIMIT or OFFSET changes neither values nor rows")
        for alias, join in self.left_joins.items():
            if alias not in self.read_left and join.args.get("on") is not None:
                walker.exempt_all(join.args["on"], "nothing reads the right side; at most one match per left row is assumed and the join is listed")

    def positional(self, item):
        """A GROUP BY or ORDER BY ordinal stands for that projection; an output alias for its expression."""
        if isinstance(item, exp.Literal) and not item.is_string:
            return self.select.expressions[int(item.this) - 1]
        if isinstance(item, exp.Column) and not item.table:
            for projection in self.select.expressions:
                if projection.alias_or_name == item.name:
                    self.walker.visited.add(id(item))   # read, as the projection it names
                    return projection
        return item

    def left_side_extras(self, alias, seen=()):
        """For a column or a row clause that reads the right side of a left join: the join condition and that side's own
        row dependencies, and those of any other left join the condition itself reads."""
        join = self.left_joins[alias]
        self.read_left.add(alias)
        if self.recording_rows:
            self.row_joins.add(alias)
        refs = {ref: INDIRECT for ref in self.inherited(alias)}
        if join.args.get("on") is not None:
            found, touched = self.collect(join.args["on"], INDIRECT)
            for ref, kind in found.items():
                merge(refs, ref, kind)
            for other in sorted((touched & set(self.left_joins)) - set(seen) - {alias}):
                for ref, kind in self.left_side_extras(other, (*seen, alias)).items():
                    merge(refs, ref, kind)
        return refs

    # -- references -----------------------------------------------------------------------------------------

    def collect(self, node, mode, projection=False):
        """({reference: kind}, aliases touched) for every column below `node`; `mode` is the kind of a plain reference."""
        refs, touched = {}, set()
        self.visit(node, mode, refs, touched, projection)
        return refs, touched

    def visit(self, node, mode, refs, touched, projection):
        if isinstance(node, exp.Column):
            self.column(node, mode, refs, touched)
        elif isinstance(node, exp.Filter):
            self.visit(node.this, mode, refs, touched, projection)
            self.visit(node.args["expression"].this, INDIRECT, refs, touched, projection)
        elif isinstance(node, exp.Window):
            self.visit(node.this, mode, refs, touched, projection)
            self.walker.visited.add(id(node))
            for definition in self.window_definitions(node):
                for item in definition.args.get("partition_by") or []:
                    self.visit(item, INDIRECT, refs, touched, projection)
                order = definition.args.get("order")
                if order is not None:
                    for item in order.expressions:
                        self.visit(item, INDIRECT, refs, touched, projection)
        elif isinstance(node, exp.Query):
            self.subquery(node, refs, touched, projection)
        else:
            for child in node.iter_expressions():
                self.visit(child, mode, refs, touched, projection)

    def window_definitions(self, node, seen=()):
        """The window itself and every named window it is defined from, to the end of the chain."""
        found = [node]
        name = node.args.get("alias")
        if name is not None:
            if name.name in seen or name.name not in self.windows:
                raise Unresolved(UNSUPPORTED_CONSTRUCT)
            found += self.window_definitions(self.windows[name.name], (*seen, name.name))
        return found

    def subquery(self, node, refs, touched, projection):
        """A subquery (in WHERE, HAVING or a join condition): everything it reads, and its rows, become indirect."""
        if projection:
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        inner = node if id(node) in self.subqueries else node.this
        if id(inner) not in self.subqueries:
            raise Unresolved(UNSUPPORTED_CONSTRUCT)
        subscope = self.subqueries[id(inner)]
        result = self.walker.walk(subscope)
        for alias in self.walker.escapes.get(id(subscope), ()):
            if alias in self.aliases:
                touched.add(alias)
            else:
                self.walker.escapes.setdefault(id(self.scope), set()).add(alias)
        for edge in result.edges.values():
            for ref in edge:
                merge(refs, ref, INDIRECT)
        for ref in result.rows:
            merge(refs, ref, INDIRECT)

    def column(self, node, mode, refs, touched):
        alias, name = node.table, node.name
        self.walker.visited.add(id(node))
        if not alias:
            raise Unresolved(AMBIGUOUS_COLUMN)
        source = self.source(alias)
        if alias in self.aliases:
            touched.add(alias)
        else:
            # a correlated reference: every scope between this one and the one that defines the alias reads it
            current = self.scope
            while current is not None and alias not in current.sources:
                self.walker.escapes.setdefault(id(current), set()).add(alias)
                current = current.parent
        if source.leaf is not None:
            merge(refs, f"{source.leaf}.{name}", mode)
            return
        if name not in source.result.edges:
            raise Unresolved(UNKNOWN_COLUMN)
        for ref, kind in source.result.edges[name].items():
            merge(refs, ref, kind if mode == DIRECT else INDIRECT)


# -- parsing, qualifying and the failure codes ------------------------------------------------------------------


def parse_one(sql):
    """The one query a compiled SQL text holds; Unresolved(code) otherwise (R9)."""
    try:
        statements = sqlglot.parse(sql, dialect="postgres")
    except RecursionError:
        raise Unresolved(PARSE_ERROR) from None
    except Exception:  # noqa: BLE001 - the parser's own message is never kept (R15)
        raise Unresolved(PARSE_ERROR) from None
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise Unresolved(NOT_A_QUERY)
    statement = statements[0]
    if not isinstance(statement, exp.Query):
        raise Unresolved(NOT_A_QUERY)
    if any(isinstance(n, (exp.Intersect, exp.Except)) for n in statement.walk()):
        raise Unresolved(UNSUPPORTED_CONSTRUCT)
    return statement


def table_nodes(tree):
    """Every Table that names a relation (not a CTE reference, which has no schema)."""
    ctes = {cte.alias for cte in tree.find_all(exp.CTE)}
    return [t for t in tree.find_all(exp.Table) if not (t.name in ctes and not t.db)]


def read_relations(tree, resolve_leaf):
    """The relation names the tree reads, with identifiers folded as PostgreSQL folds them (unquoted: lower case; quoted:
    exact); Unresolved(unknown_relation) for any that does not resolve."""
    found = set()
    for table in table_nodes(normalize_identifiers(tree.copy(), dialect="postgres")):
        relation, _ = resolve_leaf(table.db, table.name)
        found.add(relation)
    return found


def read_model_names(sql, resolve_leaf):
    """The names of the models a SQL text reads (identifiers folded), whatever else about it fails: the relations that do not
    resolve and a text that does not parse are skipped. Used only to order the analysis."""
    try:
        tree = normalize_identifiers(parse_one(sql), dialect="postgres")
    except Exception:  # noqa: BLE001 - a text that does not parse has no order to contribute
        return set()
    found = set()
    for table in table_nodes(tree):
        try:
            relation, is_model = resolve_leaf(table.db, table.name)
        except Unresolved:
            continue
        if is_model:
            found.add(relation)
    return found


def check_upstream_columns(tree, resolve_leaf, names_by_relation):
    """Unresolved(upstream_columns_unknown) when the tree reads a model whose output names are not available: a column of it
    would otherwise be taken on trust (qualification validates a column only against a relation whose columns it knows).
    Sources and seeds, whose columns are declared nowhere, keep that documented behaviour; a model never does."""
    for table in table_nodes(normalize_identifiers(tree.copy(), dialect="postgres")):
        _, is_model = resolve_leaf(table.db, table.name)
        if is_model and (table.db, table.name) not in names_by_relation:
            raise Unresolved(UPSTREAM_COLUMNS_UNKNOWN)


def build_schema(names_by_relation):
    schema = {}
    for (db, name), columns in names_by_relation.items():
        schema.setdefault(db, {})[name] = {column: "TEXT" for column in columns}
    return schema


def qualified(tree, schema):
    """The tree with every column qualified and every star expanded, or Unresolved(code)."""
    for table in tree.find_all(exp.Table):
        table.set("catalog", None)
    original = tree.copy()
    check_unqualified_columns(tree, schema)
    try:
        result = qualify(tree, dialect="postgres", schema=schema, validate_qualify_columns=True, expand_stars=True,
                         identify=False)
    except OptimizeError:
        raise Unresolved(failure_code(original, schema)) from None
    except RecursionError:
        raise Unresolved(PARSE_ERROR) from None
    except Exception:  # noqa: BLE001
        raise Unresolved(PARSE_ERROR) from None
    if any(is_projection_star(star) for star in result.find_all(exp.Star)):
        raise Unresolved(UNEXPANDABLE_STAR)
    return result


def check_unqualified_columns(tree, schema):
    """A bare column name in a select that joins a relation of unknown columns (a source) could belong to it: ambiguous."""
    try:
        scopes = list(traverse_scope(tree))
    except Exception:  # noqa: BLE001 - qualification reports what is wrong with the tree
        return
    for scope in scopes:
        select = scope.expression
        if not isinstance(select, exp.Select):
            continue
        parts = [select.args["from_"].this] if select.args.get("from_") else []
        parts += [join.this for join in select.args.get("joins") or []]
        unknown = [p for p in parts if isinstance(scope.sources.get(p.alias_or_name), exp.Table)
                   and not schema.get(p.db, {}).get(p.name)]
        if len(parts) > 1 and unknown and scope.unqualified_columns:
            raise Unresolved(AMBIGUOUS_COLUMN)


def is_projection_star(star):
    """A star that is a selected column (`*` or `t.*`), not the argument of count(*)."""
    return not isinstance(star.parent, (exp.Count, exp.Dot))


def has_projection_star(tree):
    return any(isinstance(item, exp.Star) or (isinstance(item, exp.Column) and isinstance(item.this, exp.Star))
               for select in tree.find_all(exp.Select) for item in select.expressions)


def failure_code(tree, schema):
    """ambiguous_column when a bare column name is held by two sources of its select, else unknown_column."""
    try:
        loose = qualify(tree.copy(), dialect="postgres", schema=schema, validate_qualify_columns=False,
                        expand_stars=True, identify=False)
        if any(is_projection_star(star) for star in loose.find_all(exp.Star)):
            return UNEXPANDABLE_STAR
        for scope in traverse_scope(loose):
            for column in scope.unqualified_columns:
                holders = 0
                for source in scope.sources.values():
                    if isinstance(source, exp.Table):
                        known = schema.get(source.db, {}).get(source.name, {})
                    else:
                        known = {s.alias_or_name for s in source.expression.selects}
                    holders += column.name in known
                if holders > 1:
                    return AMBIGUOUS_COLUMN
    except OptimizeError as exc:
        if "missing source schemas" in str(exc):  # classification only: the text is never kept
            return UNEXPANDABLE_STAR if has_projection_star(tree) else AMBIGUOUS_COLUMN
        return UNKNOWN_COLUMN
    except Exception:  # noqa: BLE001
        return UNKNOWN_COLUMN
    return UNKNOWN_COLUMN


def output_names(statement, names_by_relation):
    """The output column names of the outermost projection, stars expanded from known relations; None if unknown."""
    ctes = {cte.alias: cte.this for cte in statement.find_all(exp.CTE)}

    def names_of(query):
        query = query.unnest() if isinstance(query, exp.Subquery) else query
        if isinstance(query, exp.SetOperation):
            return names_of(query.left)
        if not isinstance(query, exp.Select):
            return None
        out = []
        for index, projection in enumerate(query.expressions):
            if isinstance(projection, exp.Star) or (isinstance(projection, exp.Column) and isinstance(projection.this, exp.Star)):
                found = star_names(query, projection.table if isinstance(projection, exp.Column) else "")
                if found is None:
                    return None
                out += found
            elif isinstance(projection, (exp.Alias, exp.Column)):
                out.append(projection.alias_or_name)
            else:
                out.append(f"_col_{index}")
        return out

    def source_names(source):
        if isinstance(source, exp.Subquery):
            return names_of(source)
        if isinstance(source, exp.Table):
            if not source.db and source.name in ctes:
                return names_of(ctes[source.name])
            return names_by_relation.get((source.db, source.name))
        return None

    def star_names(query, qualifier):
        parts = [query.args["from_"].this] if query.args.get("from_") else []
        parts += [join.this for join in query.args.get("joins") or []]
        out = []
        for part in parts:
            if qualifier and part.alias_or_name != qualifier:
                continue
            found = source_names(part)
            if found is None:
                return None
            out += found
        return out

    try:
        return names_of(statement)
    except Exception:  # noqa: BLE001
        return None


def analyze_sql(sql, resolve_leaf, names_by_relation):
    """The NodeLineage of one compiled SQL text. Never raises for a bad query: it returns it unresolved with a code."""
    statement = None
    relations = None
    try:
        statement = parse_one(sql)
        relations = read_relations(statement, resolve_leaf)
        tree = qualified(statement.copy(), build_schema(names_by_relation))
        check_upstream_columns(statement, resolve_leaf, names_by_relation)   # after qualification: its own reason codes win
        scope = build_scope(tree)
        walker = Walker(resolve_leaf)
        result = walker.walk(scope)
        walker.check_complete()
        assumptions = sorted(walker.assumed.values(), key=lambda e: (e["right"], e["relations"], e["left_keys"], e["right_keys"], e["read"]))
    except Unresolved as failure:
        names = output_names(statement, names_by_relation) if statement is not None else None
        return NodeLineage(names, {}, set(), relations, failure.code)
    except RecursionError:
        return NodeLineage(None, {}, set(), relations, PARSE_ERROR)
    except Exception:  # noqa: BLE001 - nothing the parser or the optimizer says is kept
        return NodeLineage(None, {}, set(), relations, PARSE_ERROR)
    return NodeLineage(result.columns, result.edges, result.rows, relations, assumptions=assumptions)


def make_resolver(manifest):
    """resolve_leaf for a manifest: (schema, name) -> (relation name, is a model), or Unresolved(unknown_relation)."""
    def resolve_leaf(schema, name):
        key = manifest.resolve(schema, name)
        node = manifest.nodes.get(key)
        if key is None or (node is not None and node.kind not in ("model", "seed", "snapshot")):
            raise Unresolved(UNKNOWN_RELATION)
        if node is not None and node.kind == "model":
            return node.name, True
        return key, False   # a source, seed or snapshot is a leaf: nothing here is computed from a changed contract

    return resolve_leaf


def published_names(manifest, results):
    """{(schema, name): output columns} for every model whose output names are known, resolved or not."""
    return {manifest.nodes[key].relation: found.columns for key, found in results.items()
            if manifest.nodes[key].kind == "model" and manifest.nodes[key].relation and found.columns}


def analysis_order(manifest, resolve_leaf):
    """Node keys so that each follows every model it reads, by `depends_on` and by the relations its SQL names (a hard-coded
    relation is not in `depends_on`). Deterministic: depth-first over sorted keys; an edge back to a node still being visited
    (a cycle through hard-coded names) is ignored, so the first node reached from the smallest key is analysed before the
    relation it reads (and is then unresolved, `upstream_columns_unknown`)."""
    reads = {}
    for key, node in manifest.nodes.items():
        deps = {d for d in node.depends_on if d in manifest.nodes}
        if not node.attached and not node.unresolved and node.compiled_code is not None:
            deps |= {f"model:{name}" for name in read_model_names(node.compiled_code, resolve_leaf)
                     if f"model:{name}" in manifest.nodes}
        reads[key] = sorted(deps)
    done, state = [], {}

    def visit(key):
        if key in state:
            return
        state[key] = "open"
        for dependency in reads[key]:
            visit(dependency)
        state[key] = "done"
        done.append(key)

    for key in sorted(reads):
        visit(key)
    return done


def analyze_manifest(manifest):
    """{node key: NodeLineage} for every model and singular test, in dependency order. Generic tests have no lineage
    of their own (they are attached to a model column) and are not in the result."""
    names = {}
    found = {}
    resolve_leaf = make_resolver(manifest)
    for key in analysis_order(manifest, resolve_leaf):
        node = manifest.nodes[key]
        if node.attached:
            continue
        if node.unresolved:
            found[key] = NodeLineage(None, {}, set(), None, node.unresolved)
            continue
        found[key] = analyze_sql(node.compiled_code, resolve_leaf, names)
        if node.kind == "model" and node.relation and found[key].columns:
            names[node.relation] = found[key].columns
    return found
