import json, subprocess, os, re
env=os.environ.copy()
env.update({"ZOTERO_LOCAL":"true","PYTHONUTF8":"1","ZOTERO_EMBEDDING_MODEL":"sentence-transformers/all-MiniLM-L6-v2","HF_HUB_OFFLINE":"1"})
p=subprocess.Popen(["/Users/liumingjie/.venv/bin/zotero-mcp","serve"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env=env,bufsize=1)
def send(o): p.stdin.write(json.dumps(o)+"\n"); p.stdin.flush()
def read():
    for line in p.stdout:
        line=line.strip()
        if not line: continue
        try: d=json.loads(line)
        except: continue
        if "id" in d: return d
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"d","version":"1"}}}); read()
send({"jsonrpc":"2.0","method":"notifications/initialized"})
queries=[
 "公司不能清偿到期债务时，未届出资期限的股东是否应提前缴纳出资",
 "股东期限利益与债权人保护的冲突如何平衡",
 "加速到期后出资应归入公司还是直接清偿债权人",
 "董事催缴出资责任与股东失权规则",
 "认缴制下公司资本充实与债权人救济",
]
res={}
for i,q in enumerate(queries,3):
    send({"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":"zotero_semantic_search","arguments":{"query":q,"limit":10}}})
    r=read(); text="\n".join(c.get('text','') for c in r.get('result',{}).get('content',[]) if c.get('type')=='text')
    items=[]
    for m in re.finditer(r'## \d+\. (.+?)\n\*\*Type:\*\*.*?\*\*Item Key:\*\* (\w+).*?\*\*Date:\*\* (\d+).*?\*\*Authors:\*\* (.+?)\n\*\*Relevance:\*\* ([\d.]+)', text, re.S):
        items.append({"title":m.group(1).strip(),"key":m.group(2),"date":m.group(3),"authors":m.group(4).strip(),"rel":float(m.group(5))})
    res[q]=items
p.terminate()
existing={f['key'] for f in json.load(open('/tmp/zsearch_results.json'))['items']}
new={}
for q,items in res.items():
    for it in items:
        if it['key'] not in existing: new[it['key']]=it
json.dump({"queries":res,"new_items":list(new.values())},open('/tmp/semantic_results.json','w'),ensure_ascii=False,indent=2)
print("=== 语义检索各查询命中数 ===")
for q,items in res.items(): print(f"  {q[:30]}... : {len(items)} 条")
print(f"\n=== 语义检索捞到的关键词检索没命中的新文献 {len(new)} 篇 ===")
for it in new.values():
    print(f"  [{it['date']}] {it['title'][:55]} — {it['authors']} (相关度 {it['rel']})")
