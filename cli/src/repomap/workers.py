"""Functions that run in other processes, where the tracer can't see them: a function passed to Spark's udf() or
pandas_udf(), or to an RDD method like rdd.map(f), runs in Spark's Python worker processes. Its tests then look like
only the ones that call it directly, and a change to it misses every test that uses it through Spark.

This reads the source to find those hand-offs and the code that uses them:
  normalize_zone_udf = F.udf(normalize_zone, StringType())     the functions that use normalize_zone_udf
  @pandas_udf("double") def score(...)                         the functions that use score
  def clean(df): ... rdd.map(parse_line) ...                   clean
impact then adds the tests of that code to the function's own tests.
"""
import ast
from pathlib import Path

UDFS = {"udf", "pandas_udf"}
# methods that ship a function to Spark's workers (RDD, grouped data and DataFrame)
WORKER_METHODS = {"map", "flatMap", "mapPartitions", "mapPartitionsWithIndex", "mapValues", "flatMapValues",
                  "foreach", "foreachPartition", "reduceByKey", "foldByKey", "aggregateByKey", "combineByKey",
                  "applyInPandas", "applyInArrow", "mapInPandas", "mapInArrow", "foreachBatch"}
WORDS = UDFS | WORKER_METHODS


def name_of(func):
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None


def hands_off(call):
    """The expression of the function a call ships to Spark, or None."""
    if not isinstance(call, ast.Call):
        return None
    name = name_of(call.func)
    if name in UDFS or (name in WORKER_METHODS and isinstance(call.func, ast.Attribute)):
        given = call.args[:1] or [kw.value for kw in call.keywords if kw.arg in ("f", "func", "fn")]
        return given[0] if given else None
    return None


def module_file(rels, dotted):
    """'pkg.mod' -> 'pkg/mod.py' or 'pkg/mod/__init__.py' when that file is in the package, else None."""
    path = dotted.replace(".", "/")
    return next((rel for rel in (path + ".py", path + "/__init__.py") if rel in rels), None)


def walk_functions(tree, visit):
    """visit(node, qualname, top) for every node: qualname is the function it is in, as repomap.cli.functions names
    them (None at module level), and top the module-level statement it is part of (None inside a function)."""
    def walk(node, prefix, qualname, top):
        for child in ast.iter_child_nodes(node):
            here = (top or child) if qualname is None else None
            visit(child, qualname, here)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = f"{prefix}{child.name}"
                walk(child, inner + ".<locals>.", inner, None)
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{prefix}{child.name}.", qualname, here)
            else:
                walk(child, prefix, qualname, here)
    walk(tree, "", None, None)


def worker_functions(m, wanted):
    """{key of a function that runs in Spark's workers: {keys of the functions that ship or use it}}, for the
    function keys in wanted. Reads only files that mention a wanted name and a hand-off word."""
    files = {path[len(m["prefix"]):]: path for path in sorted(str(p) for p in Path(m["package"]).rglob("*.py"))}
    names = {key.split(":", 1)[1].split(".")[-1] for key in wanted}
    texts = {}
    for rel, path in files.items():
        try:
            texts[rel] = Path(path).read_text(errors="replace")
        except OSError:
            pass
    shipped = {}  # function key -> set of site function keys
    aliases = {}  # name a UDF is known by -> function key it wraps
    for rel, text in texts.items():
        if not any(name in text for name in names) or not any(word in text for word in WORDS):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        local = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                local[node.name] = f"{rel}:{node.name}"
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                for alias in node.names:
                    target = module_file(files, f"{node.module}.{alias.name}")
                    source = module_file(files, node.module)
                    local[alias.asname or alias.name] = ("module", target) if target else \
                        f"{source}:{alias.name}" if source else None
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    target = module_file(files, alias.name)
                    if target and alias.asname:
                        local[alias.asname] = ("module", target)

        def key_of(expr):
            if isinstance(expr, ast.Name):
                found = local.get(expr.id)
                return found if isinstance(found, str) else None
            if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
                found = local.get(expr.value.id)
                if isinstance(found, tuple):
                    return f"{found[1]}:{expr.attr}"
            return None

        def visit(node, qualname, top):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and qualname is None:
                if any(name_of(d.func if isinstance(d, ast.Call) else d) in UDFS for d in node.decorator_list):
                    aliases[node.name] = f"{rel}:{node.name}"
                return
            target = key_of(hands_off(node)) if isinstance(node, ast.Call) else None
            if not target or target not in wanted:
                return
            if qualname:
                shipped.setdefault(target, set()).add(f"{rel}:{qualname}")
            elif isinstance(top, ast.Assign) and len(top.targets) == 1 and isinstance(top.targets[0], ast.Name):
                aliases[top.targets[0].id] = target
            else:
                shipped.setdefault(target, set())

        walk_functions(tree, visit)
    aliases = {alias: target for alias, target in aliases.items() if target in wanted}
    if aliases:  # the functions that call a UDF by the name it was given
        for rel, text in texts.items():
            if not any(alias in text for alias in aliases):
                continue
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue

            def use(node, qualname, top):
                name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
                target = aliases.get(name)
                if target and qualname and f"{rel}:{qualname}" != target:
                    shipped.setdefault(target, set()).add(f"{rel}:{qualname}")
                elif target:
                    shipped.setdefault(target, set())

            walk_functions(tree, use)
    return shipped
