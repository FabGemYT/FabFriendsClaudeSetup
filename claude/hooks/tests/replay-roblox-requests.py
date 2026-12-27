"""Send Roblox's whole published web API through the guard, and print what stops.

WHY THIS FILE EXISTS
--------------------
Roblox Studio's bridge has one tool, `open_cloud_invoke`, with Roblox's whole web
API behind it. The guard stops a short list of exact requests (publishing a place,
going public, anything that charges) and lets the rest through. A short list is
only right if it was checked against the long one, so this sends every request
Roblox documents through the real hook and prints both sides.

It is NOT one of the suites: it needs Roblox's own file, which is about 6 MB and
changes. Run it by hand when the rules are checked again: at a harness review,
when Roblox adds requests, or when the bridge can do more than it could.

    py -3 replay-roblox-requests.py <openapi.json> [permissions.json]

  openapi.json      content/en-us/reference/cloud/openapi.json from
                    github.com/Roblox/creator-docs
  permissions.json  optional: the text the bridge's `get_permissions` returns,
                    saved to a file. Adds whether each stopped request's
                    permission is switched on.

Measured 2026-12-27: 1264 requests, 740 a permission can reach, 356 of those
change something. Stopped 27 (22 always, 5 only in the form that publishes or
pays a fee), passed 713.

HOW TO READ IT. The first list is what stops. The second is the one to read when
the numbers move: requests that change something, mention money, and are NOT
stopped. Each of those is either product config (free on purpose) or a rule that
is missing. It reads field names at every depth, because the first version read
only the top level and missed a monthly budget one level down. The third proves
the word "publish" decides nothing.
"""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(os.path.dirname(HERE), "command-guard.py")
TOOL = "mcp__Roblox_Studio__open_cloud_invoke"
METHODS = ("get", "post", "put", "patch", "delete")

MONEY_TEXT = re.compile(r"robux|fee\b|fees\b|charge|charged|payment|purchase|deposit|"
                        r"budget|funds|payout|spend|paid\b|bill|credit", re.I)
MONEY_FIELD = re.compile(r"cost|fee|budget|payment|funds|robux|price|amount", re.I)

# The same request in its loudest form and in its quietest, so a rule that only
# fires on a publish or a stated fee is told apart from one that always fires.
_LOUD_ASSET = '{"published":true,"creationContext":{"expectedPrice":100}}'
LOUD = {"query": "?versionType=Published",
        "body": '{"request":%s,"asset":%s}' % (_LOUD_ASSET, _LOUD_ASSET)}
QUIET = {"query": "?versionType=Saved",
         "body": '{"request":{"published":false,"creationContext":{"expectedPrice":0}}}'}


def one(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def body_fields(spec, op):
    """Every field name in a request's body, nested ones too.

    Nested matters: the request that sets a monthly budget for a paid service
    keeps `monthlyBudget` one level down, and a top-level reading missed it."""
    schemas = (spec.get("components") or {}).get("schemas") or {}
    names = []

    def walk(schema, depth=0):
        if not isinstance(schema, dict) or depth > 8:
            return
        if "$ref" in schema:
            walk(schemas.get(schema["$ref"].split("/")[-1]), depth + 1)
        for part in schema.get("allOf") or schema.get("oneOf") or schema.get("anyOf") or []:
            walk(part, depth + 1)
        walk(schema.get("items"), depth + 1)
        for name, inner in (schema.get("properties") or {}).items():
            if name not in names:
                names.append(name)
                walk(inner, depth + 1)

    for media in ((op.get("requestBody") or {}).get("content") or {}).values():
        walk(media.get("schema"))
    return names


def stops(method, path, form, env):
    """True if the hook stops this request. Exit 2 is a stop; anything else runs."""
    payload = json.dumps({"tool_name": TOOL, "tool_input": {
        "method": method, "endpoint": re.sub(r"\{[^}]+\}", "123", path) + form["query"],
        "body": form["body"], "studio_id": "replay"}})
    done = subprocess.run([sys.executable, GUARD, "mcp"], input=payload,
                          capture_output=True, text=True, env=env)
    return done.returncode == 2


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.stdout.reconfigure(encoding="utf-8")
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    allowed = {}
    if len(sys.argv) > 2:
        perms = json.load(open(sys.argv[2], encoding="utf-8"))
        for p in (perms.get("default") or perms).get("permissions") or []:
            allowed[p.get("scope") or p.get("name")] = bool(p.get("allowed"))

    total, reach = 0, []
    for path, item in (spec.get("paths") or {}).items():
        for m in METHODS:
            op = item.get(m)
            if not op:
                continue
            total += 1
            scopes = [s["name"] for s in op.get("x-roblox-scopes") or []]
            if scopes:
                reach.append((m.upper(), path, scopes, op))
    changing = [r for r in reach if r[0] != "GET"]

    # A home of its own, so the hook never reads or spends a real approval.
    home = tempfile.mkdtemp(prefix="roblox-replay-")
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            loud = list(pool.map(lambda r: stops(r[0], r[1], LOUD, env), reach))
            stopped = [r for r, hit in zip(reach, loud) if hit]
            quiet = list(pool.map(lambda r: stops(r[0], r[1], QUIET, env), stopped))
    finally:
        shutil.rmtree(home, ignore_errors=True)

    print("Roblox's file: %d requests, %d a permission can reach, %d of those change "
          "something" % (total, len(reach), len(changing)))
    print("stopped: %d (%d always, %d only in the form that publishes or pays a fee) "
          "| passed: %d" % (len(stopped), sum(quiet), len(stopped) - sum(quiet),
                            len(reach) - len(stopped)))
    for (method, path, scopes, _), always in sorted(zip(stopped, quiet),
                                                    key=lambda x: (x[0][1], x[0][0])):
        state = ""
        if allowed:
            state = " | " + ", ".join(
                "%s %s" % (s, {True: "ON", False: "off"}.get(allowed.get(s), "not listed"))
                for s in scopes)
        print("  %-7s %-6s %s%s" % ("always" if always else "if said", method, path, state))

    hit = {(r[0], r[1]) for r in stopped}
    money = []
    for method, path, scopes, op in changing:
        if (method, path) in hit:
            continue
        text = MONEY_TEXT.search(one(op.get("summary")) + " " + one(op.get("description")))
        fields = [f for f in body_fields(spec, op) if MONEY_FIELD.search(f)]
        if text or fields:
            money.append("  %-6s %s | %s%s%s" % (
                method, path, one(op.get("summary"))[:60],
                " | text: " + text.group(0) if text else "",
                " | fields: " + ",".join(fields) if fields else ""))
    print("\npassed, though they change something and mention money: %d" % len(money))
    print("\n".join(sorted(money)))

    word = [r for r in reach if re.search("publish", r[1] + " " + " ".join(r[2]), re.I)]
    print("\nreachable requests with the word publish in the address or permission: "
          "%d, of which stopped: %d" % (len(word), sum(1 for r in word if (r[0], r[1]) in hit)))


if __name__ == "__main__":
    main()
