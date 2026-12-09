"""MindTrace AI: offline standard-library web app and SQLite API."""
import json, sqlite3, threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from reasoning import forward_chain, resolve, parse_atom, fmt_atom, LogicParser

ROOT=Path(__file__).parent
DB=ROOT/'mindtrace.sqlite3'
LOCK=threading.Lock()

TEMPLATES={
 "Student eligibility":(["attendance_above_75(ravi)","assignments_completed(ravi)"],[{"name":"Exam eligibility","conditions":["attendance_above_75(X)","assignments_completed(X)"],"conclusion":"eligible_for_exam(X)"}]),
 "Animal classification":(["has_fur(tiger)","gives_milk(tiger)"],[{"name":"Mammal classification","conditions":["has_fur(X)","gives_milk(X)"],"conclusion":"mammal(X)"}]),
 "Travel eligibility":(["valid_ticket(lee)"],[{"name":"Boarding permission","conditions":["valid_ticket(X)"],"conclusion":"can_travel(X)"}]),
 "Smart home":(["motion_detected(office)","is_dark(office)"],[{"name":"Switch on light","conditions":["motion_detected(X)","is_dark(X)"],"conclusion":"light_on(X)"}]),
}

def dbconn():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
 c.execute('PRAGMA foreign_keys=ON')
 c.executescript('''CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, text TEXT UNIQUE NOT NULL);
 CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY, name TEXT NOT NULL, conditions TEXT NOT NULL, conclusion TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, question TEXT NOT NULL, status TEXT NOT NULL, method TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS challenges(id INTEGER PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL, explanation TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS scores(id INTEGER PRIMARY KEY, challenge_id INTEGER, correct INTEGER NOT NULL, created TEXT NOT NULL);''')
 if c.execute('SELECT COUNT(*) FROM facts').fetchone()[0]==0:
  c.executemany('INSERT INTO facts(text) VALUES(?)',[(x,) for x in TEMPLATES['Student eligibility'][0]])
  n,conds,conc=TEMPLATES['Student eligibility'][1][0]['name'],TEMPLATES['Student eligibility'][1][0]['conditions'],TEMPLATES['Student eligibility'][1][0]['conclusion']
  c.execute('INSERT INTO rules(name,conditions,conclusion) VALUES(?,?,?)',(n,json.dumps(conds),conc))
  for row in [("Does Ravi qualify for the exam?","eligible_for_exam(ravi)","Attendance and assignments both satisfy the eligibility rule."),("Is Ravi's attendance above 75%?","attendance_above_75(ravi)","The knowledge base contains this fact.")]:
   c.execute('INSERT INTO challenges(question,answer,explanation) VALUES(?,?,?)',row)
 c.commit(); return c

def data(c):
 return {'facts':[dict(x) for x in c.execute('SELECT * FROM facts ORDER BY id')], 'rules':[dict(x,conditions=json.loads(x['conditions'])) for x in c.execute('SELECT * FROM rules ORDER BY id')]}

def nl_query(text, facts, rules):
 q=text.strip().rstrip('?.!')
 if re_match:=__import__('re').search(r'\b(is|does|can|eligible|mammal|travel|qualify)\b',q,__import__('re').I):
  words=__import__('re').findall(r'[A-Za-z][A-Za-z0-9_]*',q.lower())
  people=[w for w in words if w not in {'is','does','can','a','an','the','for','if','his','her','their','student','person','animal','eligible','qualify','qualifies','exam','examination','travel','mammal','above','attendance','assignments','completed','valid','ticket'}]
  who=people[-1] if people else 'ravi'
  tokens=q.lower()
  pred='eligible_for_exam' if any(w in tokens for w in ['eligible','qualify','exam','examination']) else 'can_travel' if any(w in tokens for w in ['travel','ticket']) else 'mammal' if 'mammal' in tokens else 'attendance_above_75' if 'attendance' in tokens else None
  if pred:return f'{pred}({who})'
 raise ValueError('I could not map that wording to a known question. Try a demo question or enter a predicate such as eligible_for_exam(ravi).')

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def send(self,status,obj,ctype='application/json; charset=utf-8'):
  b=obj.encode() if isinstance(obj,str) else json.dumps(obj).encode()
  self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(b))); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(b)
 def body(self):
  size=int(self.headers.get('Content-Length','0'))
  if size>100_000: raise ValueError('Request is too large.')
  return json.loads(self.rfile.read(size) or b'{}')
 def do_GET(self):
  path=urlparse(self.path).path
  if path=='/': return self.send(200,(ROOT/'index.html').read_text(encoding='utf-8'),'text/html; charset=utf-8')
  c=dbconn()
  if path=='/api/data': return self.send(200,data(c))
  if path=='/api/templates': return self.send(200,{k:{'facts':v[0],'rules':v[1]} for k,v in TEMPLATES.items()})
  if path=='/api/history': return self.send(200,[dict(id=r['id'],question=r['question'],status=r['status'],method=r['method'],result=json.loads(r['result']),created=r['created']) for r in c.execute('SELECT * FROM history ORDER BY id DESC LIMIT 100')])
  if path=='/api/stats':
   return self.send(200,{'questions':c.execute('SELECT COUNT(*) FROM history').fetchone()[0],'supported':c.execute("SELECT COUNT(*) FROM history WHERE status='Supported'").fetchone()[0],'unknown':c.execute("SELECT COUNT(*) FROM history WHERE status='Unknown'").fetchone()[0],'facts':c.execute('SELECT COUNT(*) FROM facts').fetchone()[0],'rules':c.execute('SELECT COUNT(*) FROM rules').fetchone()[0],'challenges':c.execute('SELECT COUNT(*) FROM scores').fetchone()[0],'score':c.execute('SELECT COALESCE(SUM(correct),0) FROM scores').fetchone()[0]})
  return self.send(404,{'error':'Not found'})
 def do_POST(self):
  try:
   b=self.body(); c=dbconn(); path=urlparse(self.path).path
   if path=='/api/ask':
    question=str(b.get('question','')).strip(); method=b.get('method','hybrid'); mode=b.get('mode','simple')
    if not question or len(question)>500: raise ValueError('Enter a question under 500 characters.')
    d=data(c); query=b.get('query') or nl_query(question,[x['text'] for x in d['facts']],d['rules'])
    f=forward_chain([x['text'] for x in d['facts']],d['rules'],query)
    # Predicate KB is translated to propositional atoms only when each expression is ground.
    prop=[]
    for x in d['facts']:
     a=parse_atom(x['text'])
     if not any(v[:1].isupper() for v in a[1]): prop.append(fmt_atom(a).replace('(','_').replace(')','').replace(', ','_').upper())
    for rule in d['rules']:
     if len(rule['conditions'])==1:
      a=parse_atom(rule['conditions'][0]); z=parse_atom(rule['conclusion'])
      if not any(v[:1].isupper() for v in a[1]+z[1]): prop.append(fmt_atom(a).replace('(','_').replace(')','').replace(', ','_').upper()+' -> '+fmt_atom(z).replace('(','_').replace(')','').replace(', ','_').upper())
    atom=fmt_atom(parse_atom(query)).replace('(','_').replace(')','').replace(', ','_').upper()
    res=resolve(prop,atom)
    fc=f['supported']; rs=res['supported']
    supported=fc if method=='forward' else rs if method=='resolution' else (fc or rs)
    status='Supported' if supported else 'Unknown'
    result={'question':question,'query':query,'status':status,'supported':supported,'method':method,'forward':f,'resolution':res,'facts':[x['text'] for x in d['facts']],'rules':d['rules'],'simple':f"{query} follows from the available facts and rules." if supported else f"The current knowledge does not establish {query}.", 'technical':f"Forward chaining: {fc}. Resolution refutation: {'empty clause derived' if rs else 'no empty clause found'}."}
    c.execute('INSERT INTO history(question,status,method,result,created) VALUES(?,?,?,?,?)',(question,status,method,json.dumps(result),datetime.now(timezone.utc).isoformat())); c.commit(); return self.send(200,result)
   if path=='/api/prove':
    premises=b.get('premises',[]); goal=str(b.get('query','')).strip()
    if not isinstance(premises,list) or len(premises)>100 or not goal: raise ValueError('Add a conclusion and up to 100 premises.')
    premises=[str(x) for x in premises if str(x).strip()]
    for expr in premises+[goal]: LogicParser(expr).parse()
    return self.send(200,resolve(premises,goal))
   if path=='/api/facts':
    text=str(b.get('text','')).strip(); parse_atom(text)
    try:c.execute('INSERT INTO facts(text) VALUES(?)',(text,)); c.commit()
    except sqlite3.IntegrityError: raise ValueError('That fact already exists.')
    return self.send(201,{'ok':True})
   if path=='/api/rules':
    name=str(b.get('name','Rule')).strip()[:100]; conditions=b.get('conditions',[]); conclusion=str(b.get('conclusion','')).strip()
    if not isinstance(conditions,list) or not conditions: raise ValueError('A rule needs at least one condition.')
    for x in conditions+[conclusion]: parse_atom(x)
    c.execute('INSERT INTO rules(name,conditions,conclusion) VALUES(?,?,?)',(name,json.dumps(conditions),conclusion)); c.commit(); return self.send(201,{'ok':True})
   if path=='/api/template':
    name=b.get('name');
    if name not in TEMPLATES: raise ValueError('Unknown template.')
    facts,rules=TEMPLATES[name]; c.execute('DELETE FROM facts');c.execute('DELETE FROM rules');c.executemany('INSERT INTO facts(text) VALUES(?)',[(x,) for x in facts]);c.executemany('INSERT INTO rules(name,conditions,conclusion) VALUES(?,?,?)',[(r['name'],json.dumps(r['conditions']),r['conclusion']) for r in rules]);c.commit();return self.send(200,{'ok':True})
   if path=='/api/whatif':
    facts=[str(x) for x in b.get('facts',[])]; replacement=str(b.get('replacement','')).strip()
    if replacement:parse_atom(replacement);facts=[replacement if x==b.get('original') else x for x in facts]
    rules=[{'name':r['name'],'conditions':json.loads(r['conditions']),'conclusion':r['conclusion']} for r in c.execute('SELECT * FROM rules')]
    result=forward_chain(facts,rules,b.get('query'));return self.send(200,result)
   if path=='/api/challenge':
    row=c.execute('SELECT * FROM challenges ORDER BY RANDOM() LIMIT 1').fetchone()
    if not row:return self.send(404,{'error':'No challenges are available.'})
    return self.send(200,dict(row))
   if path=='/api/score':
    c.execute('INSERT INTO scores(challenge_id,correct,created) VALUES(?,?,?)',(int(b['id']),int(bool(b.get('correct'))),datetime.now(timezone.utc).isoformat()));c.commit();return self.send(200,{'ok':True})
   return self.send(404,{'error':'Not found'})
  except (ValueError,KeyError,json.JSONDecodeError) as e:return self.send(400,{'error':str(e)})
 def do_DELETE(self):
  p=urlparse(self.path).path;c=dbconn()
  if p.startswith('/api/facts/'):c.execute('DELETE FROM facts WHERE id=?',(p.rsplit('/',1)[1],))
  elif p.startswith('/api/rules/'):c.execute('DELETE FROM rules WHERE id=?',(p.rsplit('/',1)[1],))
  elif p.startswith('/api/history/'):c.execute('DELETE FROM history WHERE id=?',(p.rsplit('/',1)[1],))
  elif p=='/api/history':c.execute('DELETE FROM history')
  else:return self.send(404,{'error':'Not found'})
  c.commit();return self.send(200,{'ok':True})

if __name__=='__main__':
 with LOCK: dbconn().close()
 print('MindTrace AI running at http://127.0.0.1:8000')
 ThreadingHTTPServer(('127.0.0.1',8000),Handler).serve_forever()
