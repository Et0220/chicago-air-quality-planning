"""Validate and bound the optional ad hoc MCP Snowflake SELECT."""

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, traverse_scope

SERVING_VIEWS = frozenset(
    {
        "VENUE_WINDOW_SUMMARY",
        "VENUE_SEASON_DISTRIBUTION",
        "PAIRED_WINDOW_DIFF",
        "EPISODES",
        "LIVE_SENSOR_LATEST",
        "AIRNOW_LATEST",
        "COVERAGE",
    }
)
FUNCTIONS = frozenset(
    {
        "ABS",
        "ARRAY_CONTAINS",
        "AVG",
        "CAST",
        "COALESCE",
        "COUNT",
        "COUNT_IF",
        "DATE_TRUNC",
        "DAY",
        "GREATEST",
        "IF",
        "LEAST",
        "LOWER",
        "MAX",
        "MEDIAN",
        "MIN",
        "MONTH",
        "NULLIF",
        "PERCENTILE_CONT",
        "ROUND",
        "SUM",
        "UPPER",
        "YEAR",
    }
)
MAX_LIMIT = 100


def bounded_select(sql, limit=50, *, database="AIR_QUALITY"):
    """Return rendered SELECT and request cap, rejecting all other SQL before I/O."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit must be between 1 and 100")
    if not sql.strip() or len(sql) > 12000:
        raise ValueError("Provide one SELECT of at most 12,000 characters")
    try:
        trees = [t for t in parse(sql, read="snowflake") if t is not None]
    except SqlglotError as exc:
        raise ValueError("Unable to parse Snowflake SELECT") from exc
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        raise ValueError("Only a single SELECT is allowed")
    tree = trees[0]
    with_clause = tree.args.get("with_")
    if with_clause and with_clause.args.get("recursive"):
        raise ValueError("Recursive CTEs are unavailable")
    if tree.find(
        exp.Into,
        exp.Lock,
        exp.DDL,
        exp.DML,
        exp.Command,
        exp.Parameter,
        exp.Placeholder,
        exp.Lateral,
        exp.SetOperation,
    ):
        raise ValueError("Unsupported SQL construct in serving SELECT")
    if any(
        not isinstance(query, (exp.Select, exp.Subquery))
        for query in tree.find_all(exp.Query)
    ):
        raise ValueError("Only SELECT query blocks are allowed")
    for fn in tree.find_all(exp.Func):
        name = fn.name.upper() if isinstance(fn, exp.Anonymous) else fn.sql_name()
        if name not in FUNCTIONS or isinstance(fn.parent, exp.Dot):
            raise ValueError(f"Function {name} is outside the serving allowlist")
    view_count = 0
    checked_tables = set()
    try:
        for scope in traverse_scope(tree):
            for node, source in scope.selected_sources.values():
                if isinstance(source, Scope):
                    if not isinstance(source.expression, exp.Select):
                        raise ValueError("Derived tables must be SELECT queries")
                    if isinstance(node, exp.Table):
                        checked_tables.add(id(node))
                    continue
                if not isinstance(source, exp.Table) or not isinstance(
                    source.this, exp.Identifier
                ):
                    raise ValueError(
                        "Table functions and dynamic identifiers are unavailable"
                    )
                if any(
                    value is not None
                    for k, value in source.args.items()
                    if k not in {"this", "catalog", "db", "alias"}
                ):
                    raise ValueError("Table modifiers are unavailable")
                if (
                    source.name.upper() not in SERVING_VIEWS
                    or (source.catalog and source.catalog.upper() != database)
                    or (source.db and source.db.upper() != "SERVING")
                ):
                    raise ValueError(
                        "Queries can only read the seven S20 serving views"
                    )
                source.set("catalog", exp.to_identifier(database))
                source.set("db", exp.to_identifier("SERVING"))
                source.set("this", exp.to_identifier(source.name.upper()))
                checked_tables.add(id(source))
                view_count += 1
    except SqlglotError as exc:
        raise ValueError("Could not resolve SELECT sources") from exc
    if not view_count or any(
        id(t) not in checked_tables for t in tree.find_all(exp.Table)
    ):
        raise ValueError("Every SELECT source must resolve to a serving view or CTE")
    requested = tree.args.get("limit")
    if requested:
        n = requested.expression
        if not isinstance(n, exp.Literal) or not n.is_int or int(n.this) < 0:
            raise ValueError("Use a nonnegative literal LIMIT")
        fetch_limit = min(limit + 1, int(n.this))
    else:
        fetch_limit = limit + 1
    return tree.limit(fetch_limit).sql(dialect="snowflake", comments=False), limit
