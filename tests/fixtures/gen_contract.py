"""Derive the API contract from an OpenAPI document: for each operation, its query parameters,
and for a JSON body its declared fields, whether unknown fields are refused, its required
fields, the allowed values of enum fields (or of a list's items), and the same for object
fields (two levels).

    python3 tests/fixtures/gen_contract.py openapi.json all.json 1.4.72

then keep the operations the MCP calls (test_api_contract.py fails on any other) in
tests/fixtures/api_contract.json.
"""
import json
import sys

spec = json.load(open(sys.argv[1]))
comps = spec["components"]


def resolve(node):
    while isinstance(node, dict) and "$ref" in node:
        parts = node["$ref"].split("/")
        node = comps[parts[-2]][parts[-1]]
    return node


def enum_values(sub):
    """The values a field (or each item of a list field) may take, or None when it is open."""
    sub = resolve(sub)
    for branch in sub.get("anyOf", [sub]):
        branch = resolve(branch)
        branch = resolve(branch.get("items", {})) if branch.get("type") == "array" else branch
        if "enum" in branch:
            return sorted(branch["enum"])
    return None


def model(schema, depth):
    """A body model: declared fields, whether unknown ones are refused, required ones, enum
    fields' values, and the same for each field that is itself an object model (to `depth`
    levels)."""
    out = {"fields": sorted(schema.get("properties", {})),
           "closed": schema.get("additionalProperties") is False,
           "required": sorted(schema.get("required", []))}
    enums = {name: values for name, sub in schema.get("properties", {}).items()
             if (values := enum_values(sub)) is not None}
    if enums:
        out["enums"] = enums
    if depth > 1:
        nested = {}
        for name, sub in schema.get("properties", {}).items():
            sub = resolve(sub)
            if "anyOf" in sub:
                branches = [resolve(b) for b in sub["anyOf"] if resolve(b).get("type") != "null"]
                sub = branches[0] if len(branches) == 1 else sub
            if sub.get("type") == "object" and sub.get("properties"):
                nested[name] = model(sub, depth - 1)
        if nested:
            out["nested"] = nested
    return out


ops = []
for path, methods in sorted(spec["paths"].items()):
    for method, op in sorted(methods.items()):
        if not isinstance(op, dict) or method not in ("get", "post", "put", "patch", "delete"):
            continue
        query = sorted({resolve(p)["name"] for p in op.get("parameters", []) if resolve(p).get("in") == "query"})
        entry = {"method": method.upper(), "path": path, "query": query}
        content = (op.get("requestBody") or {}).get("content", {}).get("application/json")
        if content:
            schema = resolve(content["schema"])
            if "anyOf" in schema:
                schema = next((resolve(b) for b in schema["anyOf"] if resolve(b).get("type") != "null"), schema)
            entry["body"] = model(schema, 2)
        ops.append(entry)
json.dump({"api_version": sys.argv[3], "source": "docs/api/openapi.json", "operations": ops},
          open(sys.argv[2], "w"), indent=1, sort_keys=True)
print(len(ops), "operations")
