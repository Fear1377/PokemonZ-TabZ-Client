"""Compile the supplied TabZ evidence. Read DM and XLSX as text/data, never execute them."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ROOT/"review/PokemonZ-Tabs-2.6.1/PokemonZ-Tabs-2.6.1/bot/levels"
sys.path.insert(0, str(LEVELS))
from move_index import SCHEMA, PATH, alias_index, normalize

REPORT = ROOT/"validation/move-coverage.json"
NOTES = REPORT.with_suffix(".md")
ATTACKS = ROOT/"review/Attacks"
WORKBOOK = ROOT/"review/Master_Moves_Priority.xlsx"
TABLES = ("pz-move-catalog.json", "pz-move-mechanics.json", "targeted-move-hints.json")
UNITS = {
    "range": "tiles", "pp": "PP", "mp": "MP", "shape": "pattern",
    "areaOfAttack": "tiles", "squareSize": "tiles", "areaSub": "tiles",
    "charge": "charge value", "cooldown": "counter", "clock": "tick basis",
    "lineOfSight": "flag", "accuracy": "percent", "power": "base power",
    "friendlyFire": "flag", "leech": "percent", "category": "category", "type": "element",
    "targetPolicy": "allowed targets", "turnUsable": "turn value", "center": "flag",
    "projectile": "flag", "makesContact": "flag", "hidden": "flag",
    "subType": "category", "typeOfDamage": "category"
}
DM_KEYS = {key.lower(): key for key in UNITS}
DM_KEYS.update(attype="category", name="name")
MECH_KEYS = {"source_pp":"pp", "first_turn":"turnUsable"}
# Missing properties in a source are not zeros. These fields always have a
# state so a client can distinguish a missing rule from a positive denial.
REQUIRED = ("range", "shape", "lineOfSight", "cooldown", "clock", "pp", "charge", "targetPolicy")


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Repeated source key {key}")
        obj[key] = value
    return obj


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",",":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else canonical(data).encode()).hexdigest()


def workbook(path):
    """Use cell references, since blank cells are absent and QA totals follow H."""
    def text(node):
        return "".join(t.text or "" for t in node.findall(".//{*}t"))
    with ZipFile(path) as z:
        strings = ([text(n) for n in ET.fromstring(z.read("xl/sharedStrings.xml"))]
                   if "xl/sharedStrings.xml" in z.namelist() else [])
        rows = ET.fromstring(z.read("xl/worksheets/sheet1.xml")).findall(".//{*}row")
    if not rows:
        raise ValueError("Missing worksheet data")
    headers = {}
    for row in rows:
        cells = {}
        for c in row.findall("{*}c"):
            col = re.fullmatch(r"([A-Z]+)\d+", c.attrib["r"])[1]
            if col not in tuple("ABCDEFGH"):
                continue
            t, value = c.get("t"), c.findtext("{*}v", "")
            cells[col] = strings[int(value)] if t == "s" else text(c) if t == "inlineStr" else value
        if not headers:
            headers = cells
            if [headers.get(k) for k in "ABCDEFGH"] != "Move LevelUp Teach Tutor Reminder Egg Total Done".split():
                raise ValueError("Unexpected move workbook header")
            continue
        yield int(row.attrib["r"]), {headers[k]: cells.get(k, "") for k in headers}


# This deliberately recognizes a small literal subset. Calls and expressions
# remain in the report instead of being executed or reduced to estimated values.
def literal(expr):
    if expr in ("TRUE","FALSE"):
        return expr == "TRUE"
    if re.fullmatch(r"-?\d+(?:\.\d+)?",expr):
        return float(expr) if "." in expr else int(expr)
    if re.fullmatch(r'"[^"\\\[\]]*"',expr):
        return expr[1:-1]
    return None


def uncomment(source):
    def replace(m):
        word = m.group()
        return "\n"*word.count("\n") if word.startswith("/") else word
    return re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*.*?\*/',
                  replace, source, flags=re.S)


def trace_dm(files):
    """Resolve lexical type paths, proc boundaries, variable blocks and guards."""
    nodes = {}
    procedures = defaultdict(list)
    trace = defaultdict(list)
    unknown = []
    tags = {
        "parent":r"\.\.\(", "target":r"(?:if\((?:[TKM]\b|.*AccuCheck)|SameTeam\()",
        "area":r"(?:\bGetArea\(|\bAOE\(|attackarea|\bblock\(|\boview\(|\bview\()",
        "wall":r"(?:\.density|/turf/Void|LoS==)",
        "decrement":r"(?i:\bcooldown\s*(?:--|-=|=\s*(?:src\.)?cooldown\s*-))",
        "impact":r"(?:\.Damage\(|\.PureDamage\(|\.StatusEffect\(|\.Heal\()",
    }
    for file, source in files.items():
        stack = []
        for line, raw in enumerate(uncomment(source).splitlines(),1):
            code = raw.strip()
            if not code or code.startswith("#"):
                continue
            where = f"{file}:{line}"
            indent = len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
            while stack and stack[-1][0] >= indent:
                stack.pop()
            _, path, proc, guards, variables = stack[-1] if stack else (0,"","",(),False)
            if not proc:
                header = re.fullmatch(r"(/?[\w/]+)\((.*)\)", code)
                if header:
                    bits = header[1].strip("/").split("/")
                    proc = bits.pop()
                    path = "" if header[1].startswith("/") else path
                    path = "/".join([path.rstrip("/"), *(b for b in bits if b!="proc")])
                    full = path+"/"+proc
                    trace["procedures"].append([where, full, header[2]])
                    procedures[full]
                    stack.append((indent,path,proc,(),False))
                    continue
                if re.fullmatch(r"/?[\w/]+",code):
                    bits = code.strip("/").split("/")
                    if variables:
                        continue  # Uninitialized variable within a var block.
                    if bits[0] not in ("proc","var","tmp"):
                        parent = "" if code.startswith("/") else path
                        path = parent+"/"+"/".join(bits)
                        nodes.setdefault(path, {"at":where,"parent":path.rpartition("/")[0],
                                                "fields":defaultdict(list)})
                    stack.append((indent,path,"",(),bits[0] in ("var","tmp")))
                    continue
            else:
                procedures[path+"/"+proc].append([where, code])
                for name, pattern in tags.items():
                    if re.search(pattern,code):
                        trace[name].append([where,path+"/"+proc,code])
                if re.match(r"(?:if|else|for|while|switch|spawn)\b", code):
                    stack.append((indent,path,proc,guards+(code,),False))
            if not (path == "/techs" or path.startswith("/techs/")):
                continue
            node = nodes[path]
            if not proc and code.startswith("parent_type"):
                node["parent"] = code.partition("=")[2].strip().rstrip("/")
                continue
            # Inline if statements cannot be treated as unconditional.
            match = re.fullmatch(r"(?:(if\(.+\))\s*)?(?:var/[\w/]*?|src\.)?(\w+)\s*=(?!=)\s*(.*)",code)
            if not match:
                continue
            inline, var, expr = match.groups()
            key = DM_KEYS.get(var.lower())
            if not key:
                if proc and (var=="FalsePower" or literal(expr) is None):
                    unknown.append([where,path+"/"+proc,code])
                continue
            cond = " && ".join(guards + ((inline,) if inline else ()))
            value = literal(expr)
            if value is None:
                unknown.append([where,path+"/"+proc,code])
            node["fields"][key].append(dict(value=value, at=where, proc=proc, condition=cond, expression=expr))

    # Compare literal-only dependency and parent bodies against actual implementations.
    for name, lines in procedures.items():
        if lines and len(lines)==1 and re.fullmatch(r'return(?: (?:0|1|list\(\)|".*"))?',lines[0][1]):
            trace["stubs"].append([lines[0][0],name,lines[0][1]])
    trace["unsupported"] = unknown
    trace["decrement"]  # Explicit empty result if no clock was found.
    moves = {}
    for path, node in sorted(nodes.items()):
        if not path.startswith("/techs/"):
            continue
        mid = normalize(path.rsplit("/",1)[1])
        if not mid or mid in moves:
            raise ValueError("Duplicate or empty DM move ID: "+path)
        fields, lineage = defaultdict(list), []
        current = path
        while current in nodes:
            if current in lineage:
                raise ValueError("Cycle in DM type hierarchy: "+current)
            lineage.append(current)
            for key, entries in nodes[current]["fields"].items():
                fields[key].extend(dict(row, inherited=current!=path) for row in entries)
            current = nodes[current]["parent"]
        skill = procedures.get(path+"/Skill", [])
        moves[mid] = dict(path=path,at=node["at"],lineage=lineage,fields=fields,
                          executed=[row[1] for row in skill],skill=bool(skill))
    return moves, dict(trace)


def resolve_field(key, evidence):
    """Contradictions apply to one field. Ignore hints when determining mechanics."""
    row = {"value":None,"state":"unknown","unit":UNITS.get(key,"source value"),"evidence":evidence}
    facts = [e for e in evidence if e["state"] not in ("hint","shadowed","unresolved") and e["value"] is not None]
    if any(e["state"]=="unresolved" for e in evidence):
        row["state"]="unresolved"
    elif not facts:
        if evidence:
            row["state"]="hint"
    elif len({canonical(e["value"]) for e in facts}) > 1:
        row["state"]="disputed"
    else:
        best = facts[0]
        row["value"] = best["value"]
        if any(f["condition"] for f in facts):
            row["state"]="conditional"
        elif len(facts)>1 and best["state"] in ("assigned","declared","mechanics"):
            row["state"]="corroborated"
        else:
            row["state"]=best["state"]
    return row


def fields_for(mid, dm, tables):
    fields = defaultdict(list)
    for field, assignments in dm.get("fields",{}).items():
        if field=="name":
            continue
        # A runtime assignment overrides the declaration at execution time.
        # Preserve shadowed values and conditional writes for inspection.
        writes = [a for a in assignments if a["proc"] and not a["inherited"]]
        declared = [a for a in assignments if not a["proc"]]
        for a in assignments:
            if a in writes:
                state="assigned"
            elif writes or not declared or a!=declared[0]:
                state="shadowed"
            else:
                state="inherited" if a["inherited"] else "declared"
            if a["value"] is None and state!="shadowed":
                state="unresolved"
            fields[field].append(dict(value=a["value"],source=a["at"],state=state,condition=a["condition"],
                                      proc=a["proc"],expression=a["expression"]))
        fields[field].sort(key=lambda f:f["state"]=="shadowed")
    for name, state in zip((TABLES[1],TABLES[0],TABLES[2]),("mechanics","catalog","hint")):
        for key,value in tables[name].get(mid,{}).items():
            if key in ("name","glyph","description","evidence"):
                continue
            fields[MECH_KEYS.get(key,key)].append(dict(value=value,source=f"{name}#{mid}.{key}",state=state,condition=""))
    result = {key:resolve_field(key, fields[key]) for key in sorted(set(fields)|set(REQUIRED))}
    if result["cooldown"]["value"]==0 and result["cooldown"]["state"] in ("declared","assigned","corroborated"):
        result["clock"]["state"]="inapplicable"
    return result


def fingerprints(fields, dm):
    # No line numbers, workbook priorities, titles, source hashes or glyphs.
    return digest({
        "facts":{k:[f["state"],f["value"],[[e["value"],e["condition"],e.get("expression")] for e in f["evidence"]
                                           if e["state"] not in ("hint","shadowed")]] for k,f in fields.items()
                 if f["state"]!="hint"},
        "execution":dm.get("executed",[]),
    })


def compile_index():
    inputs = {}
    def read(path):
        data = path.read_bytes()
        inputs[path.name] = {"path":path.relative_to(ROOT).as_posix(),"sha256":digest(data)}
        return data

    tables = {n:json.loads(read(LEVELS/n),object_pairs_hook=unique) for n in TABLES}
    catalog, mechanics, hints = tables.values()
    dme = read(ATTACKS/"Attacks.dme").decode("cp1252")
    names = re.findall(r'(?m)^\s*#include\s+"([^"]+\.dm)"',uncomment(dme))
    if not names or len(set(names))!=len(names) or any(Path(name).name!=name for name in names):
        raise ValueError("Missing, duplicate or unsupported DM includes")
    dm, trace = trace_dm({name:read(ATTACKS/name).decode("cp1252") for name in names})
    if not dm:
        raise ValueError("Missing DM move implementations")
    ruleset = "dm-"+digest({k:v["sha256"] for k,v in inputs.items() if k!=TABLES[2]})[:24]
    read(WORKBOOK)
    rows = list(workbook(WORKBOOK))
    by_key = defaultdict(list)
    empty = []
    for row, values in rows:
        key = normalize(values["Move"])
        if key:
            by_key[key].append((row,values))
        else:
            empty.append(row)
    duplicates = {k:[v[0] for v in values] for k,values in by_key.items() if len(values)>1}
    definitions = {}
    keys = set(catalog)|set(mechanics)|set(dm)
    for mid in sorted(keys):
        if not re.fullmatch("[a-z0-9]{1,64}",mid):
            raise ValueError("Invalid stable move ID "+mid)
        c,m,source = catalog.get(mid,{}),mechanics.get(mid,{}),dm.get(mid,{})
        aliases = {v["name"] for v in (c,m) if v.get("name")}
        if source:
            aliases.add(source["path"].rsplit("/",1)[1])
            aliases.update(v["value"] for v in source["fields"].get("name",[]) if v["value"] and not v["inherited"])
        if not aliases:
            raise ValueError("Missing move title "+mid)
        name = c.get("name") or m.get("name") or sorted(aliases)[0]
        fields = fields_for(mid,source,tables)
        definition = dict(id=mid,name=name,fields=fields,rule_hash=fingerprints(fields,source))
        if mid in by_key and mid not in duplicates:
            number, values = by_key[mid][0]
            aliases.add(values["Move"])
            definition["priority"] = {"source":f"{WORKBOOK.name}#sheet1!A{number}:H{number}",**values}
        definition["aliases"] = sorted(aliases)
        if source:
            definition["dm"] = {k:source[k] for k in ("path","at","lineage","skill")}
        if m.get("glyph"):
            definition["glyph"] = m["glyph"]
        if m.get("evidence"):
            definition["mechanics_note"] = m["evidence"]
        definitions[mid]=definition
    exact, compact = alias_index(definitions)
    conflicts = {k:v for k,v in compact.items() if len(v)>1}
    disputes,coverage = {},defaultdict(Counter)
    for mid, definition in definitions.items():
        for key,field in definition["fields"].items():
            coverage[key][field["state"]]+=1
            if field["state"]=="disputed":
                disputes[mid+"."+key] = field["evidence"]
    primary = ("range","shape","cooldown","lineOfSight")
    report = {
        "ruleset":ruleset, "input_hashes":inputs, "dm_includes":names,
        "input_counts":{k:{"rows":len(t),**{f:sum(v.get(f) is not None for v in t.values()) for f in primary}}
                        for k,t in tables.items()},
        "workbook":{"rows":len(rows),"unique_keys":len(by_key),"blank_rows":empty,"duplicates":duplicates,
                    "unmatched":[{"row":i,"title":v["Move"]} for k in sorted(set(by_key)-keys) for i,v in by_key[k]]},
        "exact_alias_conflicts":{k:v for k,v in exact.items() if len(v)>1},
        "compact_alias_conflicts":conflicts, "unmatched_hints":sorted(set(hints)-keys),
        "no_dm_skill":[mid for mid in definitions if not dm.get(mid,{}).get("skill")],
        "missing_catalog_implementation":[k for k,v in catalog.items() if v.get("implemented") is False],
        "dm_trace":trace, "field_disputes":disputes, "field_coverage":dict(coverage),
        "secret_power":{f:definitions["secretpower"]["fields"][f] for f in ("range","pp","cooldown","clock")},
    }
    index = {"schema":SCHEMA,"ruleset":ruleset,"sources":inputs,"definitions":definitions}
    return index, report


def encode(index):
    """One record per line makes the generated index diffable by move."""
    rows = [canonical(mid)+":"+canonical(row) for mid,row in sorted(index["definitions"].items())]
    head = canonical({k:v for k,v in index.items() if k!="definitions"})[:-1]
    return (head+',\n"definitions":{\n'+',\n'.join(rows)+'\n}}\n').encode()


def summary(index,report):
    definitions = index["definitions"]
    n = len(definitions)
    book = report["workbook"]
    lines = [
        "# Move evidence coverage", "",
        f"Ruleset [`{index['ruleset']}`](move-coverage.json) has {n} shared definitions. "
        "The local source snapshot has no verified match to the deployed game.", "",
        "| Input | Rows | Range | Shape | Cooldown | Line of sight |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name,counts in sorted(report["input_counts"].items()):
        lines.append("| "+name+" | "+" | ".join(str(v) for v in counts.values())+" |")
    lines += [
        "",
        f"The workbook has {book['rows']} rows and {book['unique_keys']} distinct compact titles. "
        f"There are {len(book['blank_rows'])} blanks, {len(book['duplicates'])} duplicate keys and "
        f"{len(book['unmatched'])} unmatched titles. Priority and availability never define combat rules.",
        "",
        f"The index contains {len(report['compact_alias_conflicts'])} compact and "
        f"{len(report['exact_alias_conflicts'])} exact alias collisions. "
        f"{len(report['field_disputes'])} fields are disputed. Only {n-len(report['no_dm_skill'])} "
        "concrete Skill bodies appear in the supplied DM. The rest require source or live evidence.",
        "",
        "## Secret Power", "",
        "| Field | Value | State | Source |",
        "| --- | --- | --- | --- |",
    ]
    for key,f in report["secret_power"].items():
        at = ", ".join(e["source"] for e in f["evidence"] if e["state"]!="shadowed") or "No tick logic found"
        value = "—" if f["value"] is None else str(f["value"])
        lines.append(f"| {key} | {value} | {f['state']} | {at} |")
    lines += [
        "", "The counter assignment follows the parent call and precedes the target and accuracy tests. "
        "The snapshot does not establish the tick boundary, the server's handling of a failed cast or target permissions.",
        "",
        "## Remaining evidence", "",
        "- Obtain matching server-side target validation and cooldown decrement logic or time-ordered cast and readiness receipts.",
        "- Confirm area expansion and obstacle behavior in live selections. The dependency file includes a no-op AOE method, a stubbed SameTeam and a GetArea helper with line, square and wall checks.",
        "- Resolve each disputed field independently using the exact references in the [audit](move-coverage.json). Conditional assignments, unresolved expressions and default values remain distinct.",
        "- Rebuild with `python -B tools/build_move_index.py`. Use `--check` to compare all artifacts against the source.",
    ]
    return "\n".join(lines)+"\n"


def outputs():
    index,report = compile_index()
    return {PATH:encode(index), REPORT:(json.dumps(report,sort_keys=True,indent=2)+"\n").encode(),
            NOTES:summary(index,report).encode("utf8")}


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    for path,data in outputs().items():
        if args.check:
            if not path.exists() or path.read_bytes().replace(b"\r\n",b"\n")!=data:
                raise SystemExit(f"Missing or stale {path.name}")
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        print(path.name,len(data),digest(data))
