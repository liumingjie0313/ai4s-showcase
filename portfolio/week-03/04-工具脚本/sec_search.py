import json, subprocess, os, re
env=os.environ.copy()
env.update({"ZOTERO_LOCAL":"true","PYTHONUTF8":"1","ZOTERO_EMBEDDING_MODEL":"BAAI/bge-small-zh-v1.5","HF_HUB_OFFLINE":"1"})
p=subprocess.Popen(["/Users/liumingjie/.venv/bin/zotero-mcp","serve"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env=env,bufsize=1)
def send(o): p.stdin.write(json.dumps(o)+"\n"); p.stdin.flush()
def read():
    for line in p.stdout:
        line=line.strip()
        if not line: continue
        try: d=json.loads(line)
        except: continue
        if "id" in d: return d
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"w","version":"1"}}}); read()
send({"jsonrpc":"2.0","method":"notifications/initialized"})
q="股东出资期限利益是否绝对 非破产加速到期的正当性 期限利益克减与债权人保护"
send({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"zotero_semantic_search","arguments":{"query":q,"limit":8}}})
r=read(); text="\n".join(c.get('text','') for c in r.get('result',{}).get('content',[]) if c.get('type')=='text')
for m in re.finditer(r'## \d+\. (.+?)\n\*\*Type:\*\*.*?\*\*Item Key:\*\* (\w+).*?\*\*Relevance:\*\* ([\d.]+)', text, re.S):
    print(f"  [{m.group(3)}] {m.group(1)[:50]} ({m.group(2)})")
p.terminate()
