import json, urllib.request, urllib.parse, collections

BASE="http://localhost:23119/api/users/0/items"

def search(q, limit=100):
    url=BASE+"?"+urllib.parse.urlencode({"q":q,"limit":limit})
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)

def fmt(d):
    a=d.get('data',{})
    creators=a.get('creators',[])
    authors=[]
    for c in creators[:3]:
        if c.get('creatorType')=='author':
            authors.append((c.get('lastName') or c.get('name') or '?').strip())
    au='、'.join(authors) + ('等' if len(creators)>3 else '')
    return {
        "key":a.get('key',''),
        "title":a.get('title',''),
        "authors":au,
        "date":(a.get('date','') or '')[:10],
        "type":a.get('itemType',''),
        "abstract":(a.get('abstractNote','') or '')[:120].replace('\n',' '),
        "tags":[t.get('tag') for t in a.get('tags',[])][:5],
    }

queries=["股东出资加速到期","出资义务加速到期","期限利益","公司法第54条","加速到期","认缴制","入库原则","债权人保护"]
allitems={}
per={}
for q in queries:
    try:
        r=search(q)
        per[q]=len(r)
        for it in r:
            f=fmt(it)
            allitems[f['key']]=f
    except Exception as e:
        per[q]=f"ERR:{e}"

out={"per_query":per,"total_unique":len(allitems),"items":list(allitems.values())}
with open('/tmp/zsearch_results.json','w') as f:
    json.dump(out,f,ensure_ascii=False,indent=2)

print("=== 每个检索词命中 ===")
for k,v in per.items(): print(f"  {k}: {v}")
print(f"\n=== 去重后共 {len(allitems)} 条 ===")
for i,f in enumerate(allitems.values(),1):
    print(f"{i:2d}. [{f['date']}] {f['title'][:60]}")
    print(f"     作者:{f['authors']} | 类型:{f['type']} | key:{f['key']} | 标签:{f['tags']}")
