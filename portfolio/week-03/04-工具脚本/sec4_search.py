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
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"w4","version":"1"}}}); read()
send({"jsonrpc":"2.0","method":"notifications/initialized"})
q="债权人请求股东履行出资义务的诉讼 代位权 执行追加 第三人侵害债权 公司与债权人请求权优先顺位"
send({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"zotero_semantic_search","arguments":{"query":q,"limit":8}}})
r=read(); text="\n".join(c.get('text','') for c in r.get('result',{}).get('content',[]) if c.get('type')=='text')
items=[]
for m in re.finditer(r'## \d+\. (.+?)\n\*\*Type:\*\*.*?\*\*Item Key:\*\* (\w+).*?\*\*Date:\*\* (\d+).*?\*\*Relevance:\*\* ([\d.]+)', text, re.S):
    items.append((m.group(4),m.group(1).strip(),m.group(2)))
existing={f['key'] for f in json.load(open('/tmp/zsearch_results.json'))['items']}
existing |= {'WX6DDJN2','FTJ2CRD2','GJH5MI7H','T8TCJ4J8','95UGKZLE','KX8HMAB3','V2MKNRNS'}
new=0
for rel,title,key in items:
    flag='池内' if key in existing else '★新增'
    if key not in existing: new+=1
    print(f"  [{rel}] {title[:48]} ({key}) {flag}")
print(f"\n新增 {new}/{len(items)} = {round(new/len(items)*100)}% （硬指标 ≤25%）")
p.terminate()
