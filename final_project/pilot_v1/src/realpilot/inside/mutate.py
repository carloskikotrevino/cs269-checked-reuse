"""Deterministic single-edit program mutations used by the zero-inference search workers.

Each mutant replaces the source text of exactly one syntax node, so the resulting patch is a
small local diff. Two operator sets are frozen:

``S1``  relational and off-by-one edits (comparison operator, integer constant, + versus -).
``S2``  S1 plus arithmetic, bitwise and augmented operators, boolean connectives, negated
        conditions, +/-1 on index, argument, comparison, return and assignment expressions,
        variable replacement, argument and operand swaps, unwrapping a call or a binary
        expression, a small table of method swaps, slice bound removal and statement deletion.

The operator sets were written with the published QuixBugs defect classes in mind. The benchmark
is fully exposed, so any run with these operators is an instrument rehearsal.
"""
import ast
import copy

CMP = (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)
ARITH = (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod, ast.Div)
BIT = (ast.BitAnd, ast.BitOr, ast.BitXor)
SHIFT = (ast.LShift, ast.RShift)
SWAPPABLE = (ast.Add, ast.Sub, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
METHODS = {"append": "extend", "extend": "append", "min": "max", "max": "min", "any": "all",
           "all": "any", "pop": "popleft", "popleft": "pop", "lower": "upper", "upper": "lower",
           "startswith": "endswith", "endswith": "startswith", "floor": "ceil", "ceil": "floor",
           "add": "discard", "appendleft": "append"}
ATOMS = (ast.Name, ast.Constant, ast.Call, ast.Subscript, ast.Attribute, ast.List, ast.Tuple,
         ast.Dict, ast.Set, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
NUMERIC_NODES = (ast.Name, ast.Attribute, ast.Subscript, ast.Call, ast.BinOp)
OPERATOR_SETS = ("S1", "S2")


def _position(source):
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def pos(lineno, col):
        line = lines[lineno - 1]
        return starts[lineno - 1] + len(line.encode("utf-8")[:col].decode("utf-8"))
    return pos


def _family(op):
    for family in (ARITH, BIT, SHIFT):
        if isinstance(op, family):
            return family
    return ()


def _embed(parent, field, node):
    """Does replacement text for ``node`` need parentheses where it sits in ``parent``?"""
    if isinstance(node, ATOMS):
        return False
    if isinstance(parent, (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Starred,
                           ast.Await, ast.comprehension, ast.Lambda, ast.keyword)):
        return True
    if isinstance(parent, (ast.Attribute, ast.Subscript)) and field == "value":
        return True
    if isinstance(parent, ast.Call) and field == "func":
        return True
    return False


def enumerate_mutants(source, operator_set="S2"):
    """Return compilable single-edit mutants in a canonical order, without duplicates."""
    if operator_set not in OPERATOR_SETS:
        raise ValueError("Unknown operator set " + repr(operator_set))
    full = operator_set == "S2"
    tree = ast.parse(source)
    pos = _position(source)
    parents, in_fstring = {}, set()
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            children = value if isinstance(value, list) else [value]
            for child in children:
                if isinstance(child, ast.AST):
                    parents[id(child)] = (parent, field)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            in_fstring.update(id(n) for n in ast.walk(node))
    edits = []

    def span(node):
        return pos(node.lineno, node.col_offset), pos(node.end_lineno, node.end_col_offset)

    def put(op, node, text):
        start, end = span(node)
        if source[start:end] != text:
            edits.append((start, end, op, text, node.lineno))

    def put_expr(op, node, new):
        parent, field = parents[id(node)]
        text = ast.unparse(new)
        if _embed(parent, field, new):
            text = "(" + text + ")"
        put(op, node, text)

    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    outer = [f for f in functions if not any(f is not g and f in ast.walk(g) for g in functions)]
    for function in outer:
        names = {a.arg for a in ast.walk(function) if isinstance(a, ast.arg)}
        names |= {n.id for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        numeric = set()
        for node in ast.walk(function):
            targets = []
            if isinstance(node, ast.Subscript):
                inner = node.slice
                if isinstance(inner, ast.Slice):
                    targets += [inner.lower, inner.upper]
                elif isinstance(inner, ast.Tuple):
                    targets += inner.elts
                else:
                    targets.append(inner)
            elif isinstance(node, ast.Call):
                targets += [a for a in node.args if not isinstance(a, ast.Starred)]
            elif isinstance(node, ast.Compare):
                targets += [node.left] + node.comparators
            elif isinstance(node, (ast.Return, ast.Assign, ast.AugAssign)):
                targets.append(node.value)
            numeric.update(id(t) for t in targets if isinstance(t, NUMERIC_NODES))
        for node in ast.walk(function):
            if id(node) in in_fstring or not hasattr(node, "lineno"):
                continue
            parent, field = parents[id(node)]
            if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], CMP):
                for alt in CMP:
                    if not isinstance(node.ops[0], alt):
                        new = copy.deepcopy(node); new.ops = [alt()]
                        put_expr("cmp", node, new)
            if isinstance(node, ast.Constant):
                value = node.value
                if isinstance(value, bool):
                    if full:
                        put("const", node, repr(not value))
                elif isinstance(value, int):
                    for alt in (value + 1, value - 1):
                        put("const", node, repr(alt) if alt >= 0 else "(%r)" % alt)
            if isinstance(node, ast.BinOp):
                for alt in _family(node.op):
                    plain = isinstance(node.op, (ast.Add, ast.Sub)) and alt in (ast.Add, ast.Sub)
                    if not isinstance(node.op, alt) and (full or plain):
                        new = copy.deepcopy(node); new.op = alt()
                        put_expr("binop", node, new)
                if full:
                    if isinstance(node.op, SWAPPABLE):
                        new = copy.deepcopy(node); new.left, new.right = new.right, new.left
                        put_expr("operand_swap", node, new)
                    put_expr("unwrap", node, node.left)
                    put_expr("unwrap", node, node.right)
            if not full:
                continue
            if isinstance(node, ast.AugAssign):
                for alt in _family(node.op):
                    if not isinstance(node.op, alt):
                        new = copy.deepcopy(node); new.op = alt()
                        put("augop", node, ast.unparse(new))
            if isinstance(node, ast.BoolOp):
                new = copy.deepcopy(node)
                new.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
                put_expr("boolop", node, new)
            if (field == "test" and isinstance(parent, (ast.If, ast.While, ast.IfExp, ast.Assert))) or \
                    (field == "ifs" and isinstance(parent, ast.comprehension)):
                if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                    put_expr("negate", node, node.operand)
                else:
                    put_expr("negate", node, ast.UnaryOp(op=ast.Not(), operand=copy.deepcopy(node)))
            if id(node) in numeric:
                redundant = (isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub))
                             and isinstance(node.right, ast.Constant))
                if not redundant:
                    for op in (ast.Add(), ast.Sub()):
                        new = ast.BinOp(left=copy.deepcopy(node), op=op, right=ast.Constant(value=1))
                        put_expr("offby1", node, new)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and field != "func" \
                    and node.id in names:
                for alt in sorted(names - {node.id}):
                    put("name", node, alt)
            if isinstance(node, ast.Call):
                args = node.args
                if len(args) >= 2 and not any(isinstance(a, ast.Starred) for a in args):
                    for i in range(len(args) - 1):
                        new = copy.deepcopy(node)
                        new.args[i], new.args[i + 1] = new.args[i + 1], new.args[i]
                        put_expr("argswap", node, new)
                if len(args) == 1 and not node.keywords and not isinstance(args[0], ast.Starred):
                    put_expr("unwrap", node, args[0])
                target = node.func
                label = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
                if label in METHODS:
                    new = copy.deepcopy(node)
                    if isinstance(target, ast.Name):
                        new.func.id = METHODS[label]
                    else:
                        new.func.attr = METHODS[label]
                    put_expr("method", node, new)
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                low, high = node.slice.lower, node.slice.upper
                variants = []
                if low is not None:
                    variants.append((None, high))
                if high is not None:
                    variants.append((low, None))
                if low is not None and high is None:
                    variants.append((None, low))
                if high is not None and low is None:
                    variants.append((high, None))
                for new_low, new_high in variants:
                    new = copy.deepcopy(node)
                    new.slice = ast.Slice(lower=copy.deepcopy(new_low), upper=copy.deepcopy(new_high),
                                          step=copy.deepcopy(node.slice.step))
                    put_expr("slice", node, new)
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.Continue, ast.Break)) or (
                    isinstance(node, ast.Expr) and not isinstance(node.value, ast.Constant)):
                if field in ("body", "orelse", "finalbody"):
                    put("delete", node, "pass")
    seen, mutants = {source}, []
    for start, end, op, text, lineno in sorted(set(edits)):
        mutated = source[:start] + text + source[end:]
        if mutated in seen:
            continue
        try:
            compile(mutated, "<mutant>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            continue
        seen.add(mutated)
        mutants.append({"operator": op, "line": lineno, "replacement": text,
                        "original": source[start:end], "source": mutated})
    return mutants
