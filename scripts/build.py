#!/usr/bin/env python3
"""AI4S Portfolio 静态站点构建脚本。

读取 data/projects.json（唯一数据源），生成：
  - index.html                 五大展示区首页
  - docs/<page>.html           Markdown 成果独立子页面（含静态代码高亮）
  - docs/tools-stack.html      工具栈架构汇总页

用法：
  .venv/bin/python scripts/build.py

仅依赖 markdown + pygments（已装于项目 .venv）。不会修改任何原始作业文件。
"""
import json
import sys
from pathlib import Path

try:
    import markdown
except ImportError:
    sys.exit("缺少依赖：请先运行  .venv/bin/pip install markdown pygments")

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "projects.json").read_text(encoding="utf-8"))
SITE = DATA["site"]
# GitHub 仓库地址：目录型源文件在 Pages 上无目录索引，改指向仓库目录页
REPO_URL = "https://github.com/liumingjie0313/ai4s-showcase"
REPO_BRANCH = "main"

STATUS_LABEL = {
    "completed": "Completed",
    "in_progress": "In Progress",
    "pending": "Pending",
}


def badge(status: str) -> str:
    return f'<span class="badge {status}">{STATUS_LABEL.get(status, status)}</span>'


STU = SITE["student"]


def nav_html(prefix: str = "") -> str:
    """prefix 为子页面回根目录的相对前缀，如 '../'；首页为空。"""
    links = "".join(
        f'<a href="{prefix}{item["href"]}">{item["label"]}</a>'
        for item in SITE["nav"]
    )
    return f"""<header class="site-header"><div class="header-inner">
  <a class="brand" href="{prefix}index.html">{STU['name']} · AI4S Portfolio<small>{STU['studentId']} · AI FOR SOCIAL SCIENCE · 2026 FALL</small></a>
  <nav class="nav" id="site-nav">{links}</nav>
  <button class="menu-toggle theme-toggle" aria-label="展开导航" title="导航">&#9776;</button>
  <button class="theme-toggle" aria-label="切换主题" title="切换深浅色">&#9790;</button>
</div></header>"""


def footer_html(prefix: str = "") -> str:
    return f"""<footer class="site-footer"><div class="container">
  <span><strong>{STU['name']}</strong> · 学号 {STU['studentId']} · {SITE['course']} · {SITE['semester']} · 更新于 {SITE['updated']}</span>
  <span>本站为课程作业展示 · <a href="{SITE['courseIntro']}" target="_blank" rel="noopener">课程官方主页 &#8599;</a></span>
</div></footer>"""


def page_shell(title: str, body: str, prefix: str = "", doc: bool = False) -> str:
    css = f"{prefix}assets/css/style.css"
    js = f"{prefix}assets/js/main.js"
    doc_cls = ' class="doc"' if doc else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="description" content="{SITE['subtitle']} · {STU['name']}（学号 {STU['studentId']}）">
<meta name="author" content="{STU['name']}">
<title>{title} · {STU['name']} · {SITE['title']}</title>
<link rel="stylesheet" href="{css}">
</head>
<body>
{nav_html(prefix)}
<main{doc_cls} class="{'doc-shell' if doc else ''}">
{body}
</main>
{footer_html(prefix)}
<script src="{js}"></script>
</body>
</html>
"""


# ---------------------------------------------------------------- 首页各板块

def render_framework(research: dict) -> str:
    cols = ""
    for col in research["framework"]["columns"]:
        nodes = "".join(f"<li>{n}</li>" for n in col["nodes"])
        cols += f"""<div class="fw-col" data-status="{col['status']}">
  <div class="fw-weeks">{col['weeks']}</div>
  <h4>{col['name']}</h4>
  <ul class="fw-nodes">{nodes}</ul>
</div>"""
    r = research
    weeks_done = sum(1 for w in DATA["weeks"] if w["status"] == "completed")
    tools_n = len(DATA["tools"])
    m1 = next(m for m in DATA["milestones"] if m["id"] == "milestone-1")
    return f"""<section id="overview" class="container">
  <div class="hero">
    <div class="identity">
      <div class="identity-name">{STU['name']}</div>
      <div class="identity-id">学号 {STU['studentId']}</div>
      <div class="identity-course">{SITE['course']} · {SITE['semester']}</div>
    </div>
    <div class="section-kicker">Research Overview</div>
    <h1>{r['topic']}</h1>
    <div class="hero-sub"><strong>{r['subtitle']}</strong><br>{r['abstract']}</div>
    <div class="hero-meta">
      <span class="pill">&#9679; 研究问题：{r['question']}</span>
      <span class="pill">&#9679; 工具栈覆盖 5 大科研模块</span>
      <span class="pill">&#9679; W1–W{weeks_done} 已完成</span>
    </div>
    <div class="hero-stats">
      <div class="stat"><span class="stat-num">{weeks_done}<small>/9</small></span><span class="stat-label">周次完成</span></div>
      <div class="stat"><span class="stat-num">{m1['progress']}<small>%</small></span><span class="stat-label">阶段成果一</span></div>
      <div class="stat"><span class="stat-num">{tools_n}</span><span class="stat-label">自设计工具</span></div>
      <div class="stat"><span class="stat-num">5</span><span class="stat-label">科研模块</span></div>
    </div>
  </div>
  <div style="margin-top:36px">
    <div class="section-kicker">Methodology</div>
    <h2 class="section-title">{research['framework']['title']}</h2>
    <p class="section-desc">{r['methodNote']}</p>
    <div class="framework">{cols}</div>
    <p class="fw-note">{research['framework']['note']}</p>
  </div>
</section>"""


def source_link(path: str) -> str:
    """把交付物源文件路径转成 GitHub Pages 上的可下载链接。"""
    if not path:
        return ""
    p = ROOT / path
    if p.is_file():
        return f' <a href="{path}" download>下载源文件</a>'
    if p.is_dir():
        # Pages 不提供目录索引；指向 GitHub 仓库目录页（可浏览/逐个下载）
        from urllib.parse import quote
        url = f"{REPO_URL}/tree/{REPO_BRANCH}/{quote(path.strip('/'), safe='/')}" 
        return f' <a href="{url}" target="_blank" rel="noopener">源文件目录 &#8599;</a>'
    return ""


def render_timeline(weeks: list) -> str:
    items = ""
    for w in weeks:
        dels = "".join(
            f'<li>{d["name"]} {badge(d["status"])}'
            + (f' <a href="{d["page"]}">查看 &#8599;</a>' if d.get("page") else "")
            + source_link(d.get("path"))
            + "</li>"
            for d in w["deliverables"]
        )
        items += f"""<div class="tl-item" data-status="{w['status']}">
  <div class="tl-head">
    <span class="tl-week">{w['short']}</span>
    <span class="tl-title">{w['title']}</span>
    <span class="tl-meta">{w['module']} · {w['milestone']}</span>
    {badge(w['status'])}
  </div>
  <div class="tl-body">
    <p class="tl-summary">{w['summary']}</p>
    <ul>{dels}</ul>
  </div>
</div>"""
    return f"""<section id="timeline" class="container">
  <div class="section-kicker">Project Journey</div>
  <h2 class="section-title">项目之旅 · W1–W9 时间轴</h2>
  <p class="section-desc">点击每周卡片展开交付清单，可<strong>直接下载对应源文件</strong>（.md / .py / Skill 等）。状态标记：Completed 已完成 / In Progress 进行中 / Pending 待补。</p>
  <div class="timeline">{items}</div>
</section>"""


def render_milestone(ms: dict) -> str:
    cards = ""
    for c in ms["cards"]:
        if c["status"] == "pending" and not c.get("page"):
            cards += f"""<div class="card placeholder">
  <h3>{c['title']}</h3><p>{c['note']}</p>{badge(c['status'])}
</div>"""
        else:
            link = f'<a class="more" href="{c["page"]}">查看 &#8599;</a>' if c.get("page") else ""
            cards += f"""<div class="card">
  <h3>{c['title']}</h3><p>{c['note']}</p>
  <div class="card-foot">{badge(c['status'])}{link}</div>
</div>"""
    return f"""<section id="{ms['id']}" class="container">
  <div class="section-kicker">Milestone</div>
  <h2 class="section-title">{ms['label']} · {ms['week']}（{ms['weight']}）</h2>
  <div class="ms-head">
    <span class="ms-weight">{ms['weight']}</span>
    <h3>{ms['title']}</h3>
    {badge(ms['status'])}
    <p class="ms-desc">{ms['desc']}</p>
    <div class="progress"><span style="width:{ms['progress']}%"></span></div>
  </div>
  <div class="card-grid">{cards}</div>
</section>"""


def render_tools(tools: list) -> str:
    cards = ""
    tools_n = len(tools)
    for t in tools:
        link = f'<a class="more" href="{t["page"]}">架构说明 &#8599;</a>' if t.get("page") else ""
        cards += f"""<div class="card">
  <h3>{t['name']} <span class="tl-meta">v{t['version']} · {t['type']}</span></h3>
  <p>{t['desc']}</p>
  <div class="card-foot">{badge(t['status'])}{link}</div>
</div>"""
    cards += """<div class="card placeholder">
  <h3>＋ 你的下一个工具</h3><p>工具栈持续扩充中：W8 已补入 LangGraph 科研智能体与社会仿真系统。</p>""" + badge("pending") + "</div>"
    return f"""<section id="tools" class="container">
  <div class="section-kicker">Tool Stack</div>
  <h2 class="section-title">个人 AI4S 工具栈 · 自设计工具库</h2>
  <p class="section-desc">覆盖科研、仿真与法律研究流程的工具栈，含 {tools_n} 个自设计工具（均附源码或公开说明）。详见 <a href="docs/tools-stack.html">工具栈架构汇总 &#8599;</a>。</p>
  <div class="card-grid">{cards}</div>
</section>"""


def build_index() -> str:
    r = DATA["research"]
    body = (
        render_framework(r)
        + render_timeline(DATA["weeks"])
        + render_milestone(DATA["milestones"][0])
        + render_milestone(DATA["milestones"][1])
        + render_milestone(DATA["milestones"][2])
        + render_tools(DATA["tools"])
    )
    return page_shell(SITE["title"], body)


# ---------------------------------------------------------------- 子页面

MD = markdown.Markdown(extensions=["fenced_code", "tables", "attr_list", "codehilite", "toc"],
                       extension_configs={"codehilite": {"css_class": "codehilite", "guess_lang": False}})


def build_doc_page(cfg: dict) -> str:
    src = ROOT / cfg["source"]
    if not src.exists():
        html = f'<p class="tl-summary">源文件缺失：{cfg["source"]}</p>'
    else:
        MD.reset()
        html = MD.convert(src.read_text(encoding="utf-8"))
    body = f"""<div class="container">
  <a class="back-link" href="../index.html">&#8592; 返回首页</a>
  <div class="doc-crumb"><a href="../index.html">首页</a> / {cfg['crumb']}</div>
  {html}
</div>"""
    return page_shell(cfg["title"], body, prefix="../", doc=True)


def build_tools_stack() -> str:
    tools = ""
    for t in DATA["tools"]:
        arch = "".join(f"<li>{a}</li>" for a in t["arch"])
        tools += f"""<div style="margin:28px 0;padding:20px;background:var(--surface);border:1px solid var(--border);border-radius:10px">
  <h2 style="margin-top:0">{t['name']} <span class="tl-meta">{t['module']} · {t['week']} · v{t['version']}</span></h2>
  <p>{t['desc']}</p>
  <p><strong>源码路径：</strong><code>{t['path']}</code></p>
  <ol class="arch-list">{arch}</ol>
  <p><a href="{t['page'].split('/')[-1]}">查看完整说明 &#8599;</a></p>
</div>"""
    body = f"""<div class="container">
  <a class="back-link" href="../index.html">&#8592; 返回首页</a>
  <div class="doc-crumb"><a href="../index.html">首页</a> / 工具栈汇总</div>
  <h1>个人科研工具栈汇总</h1>
  <blockquote><strong>阶段成果二（W8，15%）</strong>：覆盖文献检索、综述、空缺识别、假设构建、方法设计等环节的个人工具栈，其中至少 2 个为自设计工具。</blockquote>
  <p>当前已公开 <strong>{len(DATA["tools"])} 个自设计工具</strong>，覆盖文献检索、综述、研究空缺、仿真、期限管理、案件梳理、类案检索、法律文书和财税法学习。工具栈遵循统一原则：<strong>人判断、AI 执行</strong>；关键闸口人工裁决；全过程留痕可审计。</p>
  {tools}
  <h2>待补模块</h2>
  <ul>
    <li>W6–W7：数据 Skill / 分析 Skill</li>
    <li>W8：LangGraph 科研智能体系统（显式状态 + interrupt 断点）</li>
    <li>W9：论文评审 Skill（五维模拟评审）</li>
  </ul>
  <p class="fw-note">注：W5 研究设计方案与方法审计配置已由 proposal-gen 多智能体实验补齐，见 <a href="w5-overview.html">研究概述与研究设计 &#8599;</a>。</p>
</div>"""
    return page_shell("工具栈架构汇总", body, prefix="../", doc=True)


def main():
    (ROOT / "index.html").write_text(build_index(), encoding="utf-8")
    for cfg in DATA["pages"]:
        out = ROOT / "docs" / f"{cfg['file']}.html"
        out.write_text(build_doc_page(cfg), encoding="utf-8")
        print(f"  生成 {out.relative_to(ROOT)}")
    out = ROOT / "docs" / "tools-stack.html"
    out.write_text(build_tools_stack(), encoding="utf-8")
    print(f"  生成 {out.relative_to(ROOT)}")
    print("构建完成：index.html +", len(DATA["pages"]) + 1, "个子页面")


if __name__ == "__main__":
    main()
