import json, urllib.request, urllib.parse, time

BASE="http://localhost:23119/api/users/0/items/"

def fetch(key):
    with urllib.request.urlopen(BASE+key, timeout=15) as r:
        return json.load(r).get('data',{})

# 关键词池 21 篇
kw = json.load(open('/tmp/zsearch_results.json'))['items']
keys = [f['key'] for f in kw]
# 语义新增纳入 7 篇（按 01-pool.md 裁决）
sem_keep = {'WX6DDJN2':'L22','FTJ2CRD2':'L23','GJH5MI7H':'L24','T8TCJ4J8':'L25',
            '95UGKZLE':'L26','KX8HMAB3':'L29','V2MKNRNS':'L31'}

out=[]
for i,key in enumerate(keys,1):
    d=fetch(key)
    out.append({'no':f'L{i:02d}','key':key,'title':d.get('title',''),
                'authors':'; '.join((c.get('lastName') or c.get('name') or '?') for c in d.get('creators',[]) if c.get('creatorType')=='author'),
                'date':(d.get('date','') or '')[:10],'abstract':d.get('abstractNote','') or '',
                'tags':[t.get('tag') for t in d.get('tags',[])]})
for key,no in sem_keep.items():
    d=fetch(key)
    out.append({'no':no,'key':key,'title':d.get('title',''),
                'authors':'; '.join((c.get('lastName') or c.get('name') or '?') for c in d.get('creators',[]) if c.get('creatorType')=='author'),
                'date':(d.get('date','') or '')[:10],'abstract':d.get('abstractNote','') or '',
                'tags':[t.get('tag') for t in d.get('tags',[])]})

json.dump(out,open('/tmp/extraction_source.json','w'),ensure_ascii=False,indent=2)
print(f'抓取 {len(out)} 篇完整摘要')
for f in out:
    print(f"{f['no']} | {f['date'][:4]} | {f['title'][:38]} | 摘要 {len(f['abstract'])} 字")
