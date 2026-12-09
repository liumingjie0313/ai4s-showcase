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
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"v","version":"1"}}}); read()
send({"jsonrpc":"2.0","method":"notifications/initialized"})
q="股东出资加速到期制度中，如何认定公司不能清偿到期债务？出资应入库还是直接清偿债权人？"
send({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"zotero_semantic_search","arguments":{"query":q,"limit":10}}})
r=read(); text="\n".join(c.get('text','') for c in r.get('result',{}).get('content',[]) if c.get('type')=='text')
print(text[:5000])
p.terminate()
