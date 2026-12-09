import json, subprocess, os, sys, threading, queue

env=os.environ.copy()
env.update({"ZOTERO_LOCAL":"true","PYTHONUTF8":"1","ZOTERO_EMBEDDING_MODEL":"sentence-transformers/all-MiniLM-L6-v2","HF_HUB_OFFLINE":"1"})

p=subprocess.Popen(["/Users/liumingjie/.venv/bin/zotero-mcp","serve"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    text=True, env=env, bufsize=1)

def send(obj):
    p.stdin.write(json.dumps(obj)+"\n"); p.stdin.flush()

def read_resp():
    for line in p.stdout:
        line=line.strip()
        if not line: continue
        try:
            d=json.loads(line)
        except: continue
        if "id" in d: return d

send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1"}}})
r=read_resp()
send({"jsonrpc":"2.0","method":"notifications/initialized"})
send({"jsonrpc":"2.0","id":2,"method":"tools/list"})
r2=read_resp()
tools=[t['name'] for t in r2.get('result',{}).get('tools',[])]
print("可用语义工具:", [t for t in tools if 'semantic' in t.lower()])

queries=[
 "公司不能清偿到期债务时，未届出资期限的股东是否应提前缴纳出资",
 "股东期限利益与债权人保护的冲突如何平衡",
 "加速到期后出资应归入公司还是直接清偿债权人",
]
for i,q in enumerate(queries,3):
    send({"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":"zotero_semantic_search","arguments":{"query":q,"limit":8}}})
    r=read_resp()
    print(f"\n=== 查询{i-2}: {q[:35]}... ===")
    content=r.get('result',{}).get('content',[])
    for c in content:
        if c.get('type')=='text':
            t=c['text']
            print(t[:2500])
p.terminate()
