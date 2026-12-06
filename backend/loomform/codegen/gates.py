"""Quality and safety gates for generated Three.js code. The code is only ever READ here, by a
JavaScript parser. It is never run on the server. It runs in the browser, in a sandboxed iframe.

The gate accepts a small, boring subset of JavaScript: one exported function that builds a
THREE.Group out of allow-listed THREE classes with bounded loops. Anything else is refused."""
from dataclasses import dataclass, field

import esprima

MAX_BYTES = 24_000
MAX_LINES = 700
MAX_LOOP = 64
MAX_LOOP_PRODUCT = 4096
MAX_MESHES = 2000
MAX_NUMBER_ARG = 1000

ALLOWED_NEW = {
    "Group", "Mesh", "BoxGeometry", "SphereGeometry", "CylinderGeometry", "ConeGeometry", "TorusGeometry",
    "PlaneGeometry", "CapsuleGeometry", "LatheGeometry", "RingGeometry", "MeshStandardMaterial", "MeshPhysicalMaterial",
    "MeshBasicMaterial", "MeshLambertMaterial", "Color", "Vector2", "Vector3", "Euler", "Quaternion",
}
ALLOWED_GLOBALS = {"Math", "Number", "undefined", "Infinity", "NaN"}
FORBIDDEN_NAMES = {
    "eval", "Function", "window", "document", "globalThis", "self", "top", "parent", "frames", "postMessage", "fetch",
    "import", "require", "XMLHttpRequest", "WebSocket", "setTimeout", "setInterval", "setImmediate", "Worker", "SharedWorker",
    "localStorage", "sessionStorage", "indexedDB", "navigator", "location", "constructor", "prototype", "__proto__",
    "Reflect", "Proxy", "Symbol", "Object", "JSON", "console", "process", "Atomics", "WebAssembly", "Date", "Promise",
    "importScripts", "opener", "name_", "cookie", "alert", "prompt", "confirm", "open", "close", "Image", "Audio", "Blob",
}
FORBIDDEN_PROPS = {"constructor", "prototype", "__proto__", "__defineGetter__", "__defineSetter__", "__lookupGetter__",
                   "__lookupSetter__", "call", "apply", "bind", "toString", "valueOf", "getPrototypeOf", "defineProperty",
                   "innerHTML", "outerHTML", "src", "href", "cookie", "domain", "location", "caller", "callee", "arguments"}
ALLOWED_MATH = {"sin", "cos", "tan", "abs", "sqrt", "pow", "min", "max", "floor", "ceil", "round", "PI", "atan2", "atan", "asin", "acos", "hypot", "sign", "random_not_allowed"}
ALLOWED_STATEMENTS = {"VariableDeclaration", "VariableDeclarator", "ExpressionStatement", "ForStatement", "IfStatement",
                      "BlockStatement", "ReturnStatement", "EmptyStatement"}
ALLOWED_EXPRESSIONS = {"Identifier", "Literal", "ArrayExpression", "ObjectExpression", "Property", "BinaryExpression",
                       "UnaryExpression", "LogicalExpression", "ConditionalExpression", "AssignmentExpression",
                       "UpdateExpression", "MemberExpression", "CallExpression", "NewExpression", "StaticMemberExpression",
                       "ComputedMemberExpression", "SequenceExpression"}


@dataclass
class GateResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "stats": self.stats}


class _Walker:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.declared: set[str] = {"THREE"}
        self.loop_vars: set[str] = set()
        self.meshes = 0
        self.nodes = 0

    def err(self, msg: str) -> None:
        if msg not in self.errors and len(self.errors) < 12:
            self.errors.append(msg)

    # ---- statements -------------------------------------------------------------------
    def block(self, body, mult: int) -> None:
        for st in body:
            self.stmt(st, mult)

    def stmt(self, n, mult: int) -> None:
        t = n.type
        self.nodes += 1
        if t not in ALLOWED_STATEMENTS:
            self.err(f"{t} is not allowed")
            return
        if t == "VariableDeclaration":
            for d in n.declarations:
                if d.id.type != "Identifier":
                    self.err("destructuring is not allowed")
                    continue
                if d.id.name in FORBIDDEN_NAMES:
                    self.err(f"the name {d.id.name!r} is not allowed")
                self.declared.add(d.id.name)
                if d.init is not None:
                    self.expr(d.init, mult)
        elif t == "ExpressionStatement":
            self.expr(n.expression, mult)
        elif t == "BlockStatement":
            self.block(n.body, mult)
        elif t == "IfStatement":
            self.expr(n.test, mult)
            self.stmt(n.consequent, mult)
            if n.alternate is not None:
                self.stmt(n.alternate, mult)
        elif t == "ReturnStatement":
            if n.argument is not None:
                self.expr(n.argument, mult)
        elif t == "ForStatement":
            bound = self.check_for(n)
            self.stmt(n.body, mult * bound)
            if mult * bound > MAX_LOOP_PRODUCT:
                self.err(f"nested loops run more than {MAX_LOOP_PRODUCT} times")

    def check_for(self, n) -> int:
        """Only: for (let i = <number>; i < <number>; i++) with at most MAX_LOOP turns."""
        try:
            d = n.init.declarations[0]
            var = d.id.name
            start = d.init.value
            test = n.test
            ok = (test.type == "BinaryExpression" and test.operator in ("<", "<=") and test.left.name == var
                  and test.right.type == "Literal" and isinstance(test.right.value, (int, float)) and isinstance(start, (int, float)))
            upd = n.update
            ok = ok and upd.type == "UpdateExpression" and upd.operator == "++" and upd.argument.name == var and len(n.init.declarations) == 1
            if not ok:
                raise ValueError
            turns = int(test.right.value - start + (1 if test.operator == "<=" else 0))
        except (AttributeError, ValueError, TypeError, IndexError):
            self.err("loops must look like: for (let i = 0; i < 12; i++)")
            return 1
        if turns > MAX_LOOP or turns < 0:
            self.err(f"a loop may run at most {MAX_LOOP} times")
            turns = MAX_LOOP
        self.declared.add(var)
        self.loop_vars.add(var)
        return max(turns, 1)

    # ---- expressions ------------------------------------------------------------------
    def expr(self, n, mult: int) -> None:
        self.nodes += 1
        t = n.type
        if t not in ALLOWED_EXPRESSIONS:
            self.err(f"{t} is not allowed")
            return
        if t == "Identifier":
            if n.name in FORBIDDEN_NAMES:
                self.err(f"the name {n.name!r} is not allowed")
            elif n.name not in self.declared and n.name not in ALLOWED_GLOBALS:
                self.err(f"{n.name!r} is not defined in the function")
        elif t == "Literal":
            if getattr(n, "regex", None):
                self.err("regular expressions are not allowed")
            if isinstance(n.value, str) and len(n.value) > 200:
                self.err("a string is too long")
        elif t == "ArrayExpression":
            for e in n.elements:
                if e is not None:
                    self.expr(e, mult)
        elif t == "ObjectExpression":
            for p in n.properties:
                if p.type != "Property" or p.computed or p.kind != "init":
                    self.err("object properties must be plain names")
                    continue
                key = p.key.name if p.key.type == "Identifier" else getattr(p.key, "value", None)
                if key in FORBIDDEN_PROPS or key in FORBIDDEN_NAMES:
                    self.err(f"the property {key!r} is not allowed")
                self.expr(p.value, mult)
        elif t in ("BinaryExpression", "LogicalExpression"):
            self.expr(n.left, mult)
            self.expr(n.right, mult)
        elif t == "UnaryExpression":
            if n.operator not in ("-", "+", "!"):
                self.err(f"the operator {n.operator!r} is not allowed")
            self.expr(n.argument, mult)
        elif t == "ConditionalExpression":
            for part in (n.test, n.consequent, n.alternate):
                self.expr(part, mult)
        elif t == "SequenceExpression":
            for e in n.expressions:
                self.expr(e, mult)
        elif t == "AssignmentExpression":
            if n.left.type not in ("Identifier", "MemberExpression", "StaticMemberExpression", "ComputedMemberExpression"):
                self.err("only variables and properties can be assigned to")
            self.expr(n.left, mult)
            self.expr(n.right, mult)
        elif t == "UpdateExpression":
            self.expr(n.argument, mult)
        elif t in ("MemberExpression", "StaticMemberExpression", "ComputedMemberExpression"):
            self.member(n, mult)
        elif t == "CallExpression":
            self.expr(n.callee, mult)
            for a in n.arguments:
                self.expr(a, mult)
        elif t == "NewExpression":
            self.new(n, mult)

    def member(self, n, mult: int) -> None:
        self.expr(n.object, mult)
        if n.computed:
            p = n.property
            allowed = (p.type == "Literal" and isinstance(p.value, (int, float))) or (p.type == "Identifier" and p.name in self.loop_vars)
            if not allowed:
                self.err("only numbers and loop counters may be used inside [ ]")
        else:
            name = n.property.name
            if name in FORBIDDEN_PROPS or name in FORBIDDEN_NAMES:
                self.err(f"the property {name!r} is not allowed")
            if n.object.type == "Identifier" and n.object.name == "Math" and name not in ALLOWED_MATH:
                self.err(f"Math.{name} is not allowed")

    def new(self, n, mult: int) -> None:
        c = n.callee
        if not (c.type in ("MemberExpression", "StaticMemberExpression") and not c.computed and c.object.type == "Identifier"
                and c.object.name == "THREE" and c.property.name in ALLOWED_NEW):
            self.err("only `new THREE.<Class>(...)` with an allowed class is permitted")
        elif c.property.name == "Mesh":
            self.meshes += mult
        for a in n.arguments:
            self.expr(a, mult)
            self.number_args(a)

    def number_args(self, a) -> None:
        if a.type == "Literal" and isinstance(a.value, (int, float)) and abs(a.value) > MAX_NUMBER_ARG:
            self.err(f"the number {a.value} is too large")
        elif a.type == "ArrayExpression":
            for e in a.elements:
                if e is not None:
                    self.number_args(e)


def check(code: str, partial: bool = False) -> GateResult:
    """Run every gate on one piece of generated code. partial=True is for the early passes of a
    build: the safety rules apply in full, but the code does not have to make a mesh yet."""
    errors: list[str] = []
    if len(code.encode()) > MAX_BYTES:
        errors.append(f"the code is longer than {MAX_BYTES} bytes")
    if code.count("\n") > MAX_LINES:
        errors.append(f"the code has more than {MAX_LINES} lines")
    if "\x00" in code:
        errors.append("the code contains a null character")
    if errors:
        return GateResult(False, errors)
    try:
        tree = esprima.parseModule(code)
    except Exception as e:  # esprima raises its own Error type
        return GateResult(False, [f"the code does not parse: {str(e)[:120]}"])
    body = tree.body
    ok_shape = (len(body) == 1 and body[0].type == "ExportNamedDeclaration" and body[0].declaration is not None
                and body[0].declaration.type == "FunctionDeclaration" and body[0].declaration.id.name == "build"
                and len(body[0].declaration.params) == 1 and body[0].declaration.params[0].name == "THREE"
                and not body[0].declaration.generator and not getattr(body[0].declaration, "isAsync", False))
    if not ok_shape:
        return GateResult(False, ["the file must be exactly: export function build(THREE) { ... }"])
    fn = body[0].declaration
    w = _Walker()
    try:
        w.block(fn.body.body, 1)
    except RecursionError:  # a very long chain such as 1+1+1+... nests deeper than the walker can follow
        return GateResult(False, ["the code is nested too deeply"])
    if w.meshes > MAX_MESHES:
        w.err(f"the code can create more than {MAX_MESHES} meshes")
    if w.meshes == 0 and not w.errors and not partial:
        w.err("the code never creates a mesh")
    last = fn.body.body[-1] if fn.body.body else None
    if not w.errors and (last is None or last.type != "ReturnStatement"):
        w.err("build must end with `return root;` (the group it built)")
    return GateResult(not w.errors, w.errors, {"bytes": len(code.encode()), "lines": code.count("\n") + 1, "mesh_sites": w.meshes, "nodes": w.nodes})
