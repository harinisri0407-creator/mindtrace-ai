"""Deterministic predicate forward chaining and propositional resolution."""
import re
from collections import deque

ATOM = re.compile(r"^\s*([A-Za-z][\w]*)\s*(?:\((.*)\))?\s*$")


def parse_atom(text):
    m = ATOM.match(text)
    if not m:
        raise ValueError(f"Invalid predicate: {text}")
    name, raw = m.groups()
    args = [] if raw is None or not raw.strip() else [x.strip() for x in raw.split(",")]
    if any(not re.fullmatch(r"[A-Za-z][\w]*", a) for a in args):
        raise ValueError("Predicate arguments must be simple names")
    return name.lower(), tuple(args)


def fmt_atom(atom):
    return atom[0] + ("(" + ", ".join(atom[1]) + ")" if atom[1] else "")


def unify(pattern, ground, env=None):
    env = dict(env or {})
    if pattern[0] != ground[0] or len(pattern[1]) != len(ground[1]):
        return None
    for p, g in zip(pattern[1], ground[1]):
        if p[:1].isupper():
            if p in env and env[p] != g:
                return None
            env[p] = g
        elif p.lower() != g.lower():
            return None
    return env


def forward_chain(facts, rules, query=None):
    known = {parse_atom(f) for f in facts}
    sources = {f: {"type": "fact", "label": fmt_atom(f), "parents": []} for f in known}
    trace = []
    changed = True
    rounds = 0
    while changed and rounds < 100:
        changed = False
        rounds += 1
        for rule in rules:
            conditions = [parse_atom(x) for x in rule["conditions"]]
            conclusion = parse_atom(rule["conclusion"])
            matches = [({}, [])]
            for cond in conditions:
                next_matches = []
                for env, used in matches:
                    for fact in list(known):
                        merged = unify(cond, fact, env)
                        if merged is not None:
                            next_matches.append((merged, used + [fact]))
                matches = next_matches
            for env, used in matches:
                result = (conclusion[0], tuple(env.get(a, a) if a[:1].isupper() else a for a in conclusion[1]))
                if result not in known:
                    known.add(result)
                    label = fmt_atom(result)
                    trace.append({"rule": rule["name"], "parents": [fmt_atom(x) for x in used], "conclusion": label})
                    sources[result] = {"type": "derived", "label": label, "parents": [fmt_atom(x) for x in used], "rule": rule["name"]}
                    changed = True
    q = parse_atom(query) if query else None
    return {"known": sorted(fmt_atom(x) for x in known), "supported": q in known if q else None,
            "trace": trace, "sources": list(sources.values()), "query": fmt_atom(q) if q else None}


class LogicParser:
    TOK = re.compile(r"\s*(<->|->|\(|\)|\bAND\b|\bOR\b|\bNOT\b|[A-Za-z][A-Za-z0-9_]*)", re.I)
    def __init__(self, text):
        self.tokens = [m.group(1) for m in self.TOK.finditer(text)]
        if "".join(self.tokens).lower() != re.sub(r"\s+", "", text).lower():
            raise ValueError("Unsupported characters in logic expression")
        self.i = 0
    def take(self, expected=None):
        if self.i >= len(self.tokens): raise ValueError("Unexpected end of expression")
        t = self.tokens[self.i]
        if expected and t.upper() != expected: raise ValueError(f"Expected {expected}")
        self.i += 1; return t
    def parse(self):
        node = self.equiv()
        if self.i != len(self.tokens): raise ValueError("Unexpected token: " + self.tokens[self.i])
        return node
    def equiv(self):
        a = self.implies()
        while self.i < len(self.tokens) and self.tokens[self.i] == "<->": self.take(); a = ("iff", a, self.implies())
        return a
    def implies(self):
        a = self.disj()
        if self.i < len(self.tokens) and self.tokens[self.i] == "->": self.take(); return ("implies", a, self.implies())
        return a
    def disj(self):
        a = self.conj()
        while self.i < len(self.tokens) and self.tokens[self.i].upper() == "OR": self.take(); a = ("or", a, self.conj())
        return a
    def conj(self):
        a = self.unary()
        while self.i < len(self.tokens) and self.tokens[self.i].upper() == "AND": self.take(); a = ("and", a, self.unary())
        return a
    def unary(self):
        if self.i < len(self.tokens) and self.tokens[self.i].upper() == "NOT": self.take(); return ("not", self.unary())
        if self.i < len(self.tokens) and self.tokens[self.i] == "(": self.take(); a = self.equiv(); self.take(")"); return a
        return ("var", self.take().upper())


def nnf(n, neg=False):
    op=n[0]
    if op == "var": return ("lit", n[1], not neg)
    if op == "not": return nnf(n[1], not neg)
    if op in ("implies", "iff"):
        a,b=n[1],n[2]
        expr=("and", ("or", ("not",a), b), ("or", ("not",b),a)) if op=="iff" else ("or",("not",a),b)
        return nnf(expr,neg)
    flip = (op=="and" and neg) or (op=="or" and neg)
    return (("or" if flip else "and"), nnf(n[1],neg), nnf(n[2],neg))


def cnf(n):
    n=nnf(n)
    def build(x):
        if x[0]=="lit": return {frozenset({(x[1],x[2])})}
        a,b=build(x[1]),build(x[2])
        if x[0]=="and": return a|b
        out=set()
        for c1 in a:
            for c2 in b:
                merged=c1|c2
                if not any((v,not s) in merged for v,s in merged): out.add(merged)
        return out
    return build(n)


def resolve(kb, query, limit=3000):
    clauses=[]
    for expr in kb:
        clauses += list(cnf(LogicParser(expr).parse()))
    query_ast=LogicParser(query).parse()
    clauses += list(cnf(query_ast,)) if False else []
    neg=cnf(("not",query_ast))
    base=set(clauses)|set(neg)
    if frozenset() in base: return {"supported":True,"trace":[],"clauses":[],"steps":0}
    agenda=deque(base); seen=set(base); trace=[]
    while agenda and len(seen)<limit:
        c1=agenda.popleft()
        for c2 in list(seen):
            for lit in c1:
                comp=(lit[0],not lit[1])
                if comp not in c2: continue
                new=frozenset((c1-{lit})|(c2-{comp}))
                if any((v,not s) in new for v,s in new) or new in seen: continue
                trace.append({"left":clause_text(c1),"right":clause_text(c2),"result":clause_text(new)})
                if not new: return {"supported":True,"trace":trace,"clauses":[clause_text(c) for c in seen]+["□"],"steps":len(trace)}
                seen.add(new); agenda.append(new)
    return {"supported":False,"trace":trace,"clauses":[clause_text(c) for c in seen],"steps":len(trace),"limit_reached":len(seen)>=limit}


def clause_text(c):
    if not c:return "□"
    return " OR ".join(("" if s else "NOT ")+v for v,s in sorted(c))
