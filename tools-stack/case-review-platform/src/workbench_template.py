"""阶段二单文件 HTML 工作台模板；占位符由构建器替换为安全数据。"""

HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light">
  <title>__CASE_TITLE__｜案件侦查工作台</title>
  <style>
    :root {
      --ink: #202621;
      --muted: #66706a;
      --paper: #f5f1e8;
      --panel: #fffdf8;
      --line: #d8d1c2;
      --line-strong: #b7ad9a;
      --accent: #9e3029;
      --accent-dark: #74211c;
      --gold: #ad741e;
      --teal: #236f64;
      --blue: #315f80;
      --shadow: 0 12px 34px rgba(45, 37, 25, .10);
      --radius: 14px;
      --mono: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
      --serif: "Songti SC", "STSong", "Noto Serif CJK SC", Georgia, serif;
      --sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      color: var(--ink);
      background:
        radial-gradient(circle at 12% 0%, rgba(173, 116, 30, .08), transparent 28rem),
        linear-gradient(180deg, #f2ede3 0, var(--paper) 24rem);
      font-family: var(--sans);
      font-size: 14px;
      line-height: 1.6;
    }
    button, input, select, textarea { font: inherit; }
    button { cursor: pointer; }
    button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible,
    [tabindex]:focus-visible {
      outline: 3px solid rgba(158, 48, 41, .25);
      outline-offset: 2px;
    }
    .topbar {
      position: sticky;
      top: 0;
      z-index: 30;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      padding: 13px 22px;
      color: #fffdf6;
      background: #202621;
      border-bottom: 3px solid var(--accent);
      box-shadow: 0 6px 22px rgba(22, 25, 21, .22);
    }
    .brand { min-width: 230px; }
    .brand-kicker {
      font-size: 11px;
      letter-spacing: .16em;
      text-transform: uppercase;
      color: #c9c1af;
    }
    .brand h1 {
      margin: 1px 0 0;
      font-family: var(--serif);
      font-size: 20px;
      letter-spacing: .04em;
      white-space: nowrap;
    }
    .top-summary {
      display: flex;
      flex: 1;
      align-items: center;
      gap: 8px;
      overflow-x: auto;
      scrollbar-width: thin;
    }
    .summary-pill {
      display: inline-flex;
      align-items: baseline;
      gap: 5px;
      padding: 5px 10px;
      border: 1px solid rgba(255, 255, 255, .18);
      border-radius: 999px;
      color: #ded8ca;
      white-space: nowrap;
      font-size: 12px;
    }
    .summary-pill b { color: #fff; font-size: 15px; }
    .summary-pill.alert { border-color: rgba(255, 139, 124, .45); color: #ffd0c8; }
    .top-actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 7px;
      max-width: 560px;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      min-height: 34px;
      padding: 6px 11px;
      color: var(--ink);
      background: var(--panel);
      border: 1px solid var(--line-strong);
      border-radius: 8px;
      transition: transform .12s ease, border-color .12s ease, background .12s ease;
    }
    .btn:hover { transform: translateY(-1px); border-color: var(--ink); }
    .btn.primary { color: #fff; background: var(--accent); border-color: var(--accent); }
    .btn.primary:hover { background: var(--accent-dark); }
    .btn.ghost-light { color: #f8f4e9; background: rgba(255, 255, 255, .06); border-color: rgba(255, 255, 255, .24); }
    .btn.ghost-light:hover { background: rgba(255, 255, 255, .13); border-color: #fff; }
    .btn.small { min-height: 29px; padding: 3px 8px; font-size: 12px; }
    .btn.danger { color: var(--accent-dark); border-color: rgba(158, 48, 41, .35); background: #fff7f4; }
    .btn[disabled] { cursor: not-allowed; opacity: .48; transform: none; }
    .overview {
      display: grid;
      grid-template-columns: minmax(0, 1.15fr) minmax(330px, .85fr);
      gap: 16px;
      padding: 18px 22px 0;
      max-width: 1900px;
      margin: 0 auto;
    }
    .section-card {
      background: rgba(255, 253, 248, .94);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
    }
    .section-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 13px 15px 10px;
      border-bottom: 1px solid var(--line);
    }
    .section-head h2 {
      margin: 0;
      font-family: var(--serif);
      font-size: 17px;
      letter-spacing: .03em;
    }
    .section-note { color: var(--muted); font-size: 12px; }
    .dimension-strip {
      display: grid;
      grid-template-columns: repeat(5, minmax(105px, 1fr));
      gap: 8px;
      padding: 12px 14px 8px;
      overflow-x: auto;
    }
    .dimension-chip {
      position: relative;
      padding: 8px 9px 8px 12px;
      overflow: hidden;
      background: #f8f4eb;
      border: 1px solid var(--line);
      border-radius: 9px;
    }
    .dimension-chip::before {
      position: absolute;
      inset: 0 auto 0 0;
      width: 4px;
      background: var(--dimension-color);
      content: "";
    }
    .dimension-chip small { display: block; color: var(--muted); font-size: 10px; }
    .dimension-chip strong { display: block; overflow: hidden; font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
    .dimension-chip b { color: var(--dimension-color); font-size: 17px; }
    .heatmap-scroll {
      display: flex;
      gap: 18px;
      min-height: 142px;
      padding: 8px 14px 14px;
      overflow-x: auto;
      align-items: flex-end;
    }
    .year-group { display: flex; gap: 5px; align-items: flex-end; }
    .year-label {
      align-self: stretch;
      display: flex;
      align-items: center;
      padding-right: 7px;
      color: var(--muted);
      border-right: 1px dashed var(--line-strong);
      font-family: var(--mono);
      font-size: 11px;
      writing-mode: vertical-rl;
      transform: rotate(180deg);
    }
    .month-cell {
      display: flex;
      width: 35px;
      min-width: 35px;
      height: 116px;
      flex-direction: column;
      justify-content: flex-end;
      gap: 4px;
      padding: 0;
      background: transparent;
      border: 0;
      color: var(--muted);
    }
    .month-bar-wrap {
      display: flex;
      height: 88px;
      align-items: flex-end;
      justify-content: center;
      padding: 0 4px;
      border-bottom: 1px solid var(--line-strong);
    }
    .month-bar {
      position: relative;
      width: 100%;
      min-height: 2px;
      background: linear-gradient(180deg, #b77728, #d5a34d);
      border-radius: 4px 4px 0 0;
      transition: filter .15s ease, transform .15s ease;
    }
    .month-cell:hover .month-bar { filter: brightness(.9); transform: scaleX(1.08); }
    .month-cell.has-flags .month-bar { background: linear-gradient(180deg, #9e3029, #d56a55); }
    .month-cell.selected .month-bar-wrap { background: rgba(158, 48, 41, .08); outline: 2px solid rgba(158, 48, 41, .35); }
    .month-cell span { font-family: var(--mono); font-size: 10px; text-align: center; }
    .month-cell .flag-dot {
      position: absolute;
      top: -5px;
      right: -5px;
      min-width: 14px;
      height: 14px;
      padding: 0 3px;
      color: #fff;
      background: var(--accent);
      border-radius: 999px;
      font: 9px/14px var(--sans);
    }
    .issue-list {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      max-height: 235px;
      padding: 12px 14px 14px;
      overflow: auto;
    }
    .issue-card {
      position: relative;
      min-width: 0;
      padding: 10px 11px;
      text-align: left;
      background: #f9f5ec;
      border: 1px solid var(--line);
      border-left: 4px solid var(--dimension-color);
      border-radius: 9px;
      transition: transform .13s ease, box-shadow .13s ease;
    }
    .issue-card:hover { transform: translateY(-2px); box-shadow: 0 8px 18px rgba(45, 37, 25, .11); }
    .issue-card.active { outline: 2px solid var(--dimension-color); background: #fffdf8; }
    .issue-meta { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11px; }
    .severity { padding: 1px 6px; border-radius: 999px; font-weight: 700; }
    .severity.high { color: #84221d; background: #f8d8d2; }
    .severity.medium { color: #80500f; background: #f7e7c9; }
    .severity.low { color: #285c55; background: #dcefee; }
    .issue-card h3 { margin: 4px 0 3px; overflow: hidden; font-family: var(--serif); font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
    .issue-card p { display: -webkit-box; margin: 0; overflow: hidden; color: #59625d; font-size: 11px; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
    .empty-state { padding: 24px 16px; color: var(--muted); text-align: center; }
    .workspace {
      display: grid;
      grid-template-columns: 252px minmax(0, 1fr);
      gap: 16px;
      align-items: start;
      max-width: 1900px;
      margin: 16px auto 42px;
      padding: 0 22px;
      transition: grid-template-columns .2s ease;
    }
    .workspace.drawer-open { grid-template-columns: 252px minmax(460px, 1fr) 430px; }
    .filters-panel {
      position: sticky;
      top: 88px;
      padding: 13px;
      background: rgba(255, 253, 248, .95);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
    }
    .filters-panel h2 { margin: 0 0 10px; font-family: var(--serif); font-size: 16px; }
    .field { display: grid; gap: 5px; margin-bottom: 10px; }
    .field label { color: #505953; font-size: 12px; font-weight: 650; }
    .field input, .field select, .field textarea, .inline-input {
      width: 100%;
      min-height: 35px;
      padding: 7px 9px;
      color: var(--ink);
      background: #fff;
      border: 1px solid var(--line-strong);
      border-radius: 8px;
    }
    .field textarea { min-height: 94px; resize: vertical; line-height: 1.55; }
    .check-row { display: flex; align-items: center; gap: 8px; margin: 8px 0; color: #3e4641; }
    .active-month {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin: 8px 0;
      padding: 7px 9px;
      color: var(--accent-dark);
      background: #fff2ee;
      border: 1px solid #e9c1ba;
      border-radius: 8px;
      font-size: 12px;
    }
    .filter-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-top: 12px; }
    .timeline-panel { min-width: 0; }
    .timeline-bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 9px;
      padding: 9px 12px;
      background: rgba(255, 253, 248, .88);
      border: 1px solid var(--line);
      border-radius: 11px;
    }
    .timeline-bar strong { font-family: var(--serif); font-size: 16px; }
    .jump-box { display: flex; align-items: center; gap: 7px; }
    .jump-box input { width: 205px; min-height: 33px; padding: 5px 8px; border: 1px solid var(--line-strong); border-radius: 7px; }
    .timeline { display: grid; gap: 10px; }
    .event-card {
      position: relative;
      padding: 12px 14px 10px 19px;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 12px;
      box-shadow: 0 4px 15px rgba(45, 37, 25, .055);
      cursor: pointer;
      transition: border-color .13s ease, transform .13s ease, box-shadow .13s ease;
    }
    .event-card::before {
      position: absolute;
      top: 12px;
      bottom: 12px;
      left: 7px;
      width: 3px;
      background: #c9c1b2;
      border-radius: 2px;
      content: "";
    }
    .event-card:hover, .event-card.active { border-color: #a99d87; box-shadow: 0 9px 24px rgba(45, 37, 25, .10); transform: translateY(-1px); }
    .event-card.active::before { background: var(--accent); }
    .event-topline { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 5px; }
    .badge {
      display: inline-flex;
      align-items: center;
      min-height: 22px;
      padding: 2px 7px;
      color: #4c544f;
      background: #efeae0;
      border: 1px solid #ddd5c6;
      border-radius: 999px;
      font-size: 11px;
      line-height: 1.2;
    }
    .badge.time { color: #2c465b; background: #e8f0f5; border-color: #c5d8e3; font-family: var(--mono); }
    .badge.exact { color: #1f5e55; background: #e3f1ed; border-color: #bcdcd4; }
    .badge.date_only { color: #815610; background: #f6ead2; border-color: #e7cf9f; }
    .badge.file_mtime { color: #8b3028; background: #f8e2de; border-color: #e9beb7; }
    .badge.star { color: #8a5911; background: #fff1ce; border-color: #e4c572; }
    .event-speaker { margin: 2px 0 5px; font-family: var(--serif); font-size: 16px; }
    .event-file { overflow: hidden; color: #7a817c; font-family: var(--mono); font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
    .event-content {
      display: -webkit-box;
      margin: 5px 0 8px;
      overflow: hidden;
      color: #303733;
      white-space: pre-wrap;
      word-break: break-word;
      -webkit-box-orient: vertical;
      -webkit-line-clamp: 5;
    }
    .event-tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
    .flag-tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; color: #74211c; background: #fbe5df; border: 1px solid #efbdb3; border-radius: 6px; font-size: 11px; }
    .link-tag { color: #225e70; background: #e4f2f4; border: 1px solid #b9dce1; }
    .note-preview { margin: 6px 0; padding: 6px 9px; color: #5f532c; background: #fff8dc; border-left: 3px solid #c99835; border-radius: 0 6px 6px 0; white-space: pre-wrap; }
    .event-actions { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 5px; }
    .star-button { padding: 4px 8px; color: #73501c; background: transparent; border: 1px solid #d7bf8d; border-radius: 7px; }
    .star-button.on { color: #6d4300; background: #fff0c5; border-color: #c99a3b; font-weight: 700; }
    .load-more { display: block; margin: 14px auto; }
    .detail-drawer {
      display: none;
      position: sticky;
      top: 88px;
      max-height: calc(100vh - 104px);
      flex-direction: column;
      overflow: hidden;
      background: var(--panel);
      border: 1px solid var(--line-strong);
      border-radius: var(--radius);
      box-shadow: 0 16px 40px rgba(38, 31, 22, .16);
    }
    .workspace.drawer-open .detail-drawer { display: flex; }
    .drawer-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      padding: 13px 14px;
      color: #fffdf7;
      background: #29312c;
    }
    .drawer-head h2 { margin: 0; font-family: var(--serif); font-size: 17px; }
    .drawer-head small { display: block; margin-top: 2px; color: #c7cec9; }
    .drawer-close { width: 31px; height: 31px; color: #fff; background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.2); border-radius: 8px; font-size: 19px; line-height: 1; }
    .drawer-scroll { padding: 13px 14px 18px; overflow-y: auto; }
    .drawer-block { padding: 11px 0; border-bottom: 1px solid var(--line); }
    .drawer-block:last-child { border-bottom: 0; }
    .drawer-block h3 { margin: 0 0 8px; color: #444d48; font-family: var(--serif); font-size: 14px; }
    .drawer-content { padding: 9px 10px; background: #f5f1e8; border-radius: 8px; white-space: pre-wrap; word-break: break-word; }
    .preview-box { overflow: hidden; background: #eeeadf; border: 1px solid var(--line); border-radius: 10px; }
    .preview-img { display: block; width: 100%; max-height: 360px; object-fit: contain; background: #d8d2c7; cursor: zoom-in; }
    .pdf-frame { display: block; width: 100%; height: 430px; background: #fff; border: 0; }
    .video-player { display: block; width: 100%; max-height: 330px; background: #111; }
    .frame-preview { display: block; width: 100%; max-height: 210px; margin-top: 7px; object-fit: contain; background: #e5e0d5; border-radius: 7px; }
    .preview-caption { margin: 0; padding: 7px 9px; color: #5e6762; background: #f7f3ea; font-size: 11px; }
    .context-snippets { display: grid; gap: 6px; }
    .context-snippet { padding: 7px 8px; background: #f5f1e8; border-left: 3px solid #b9ad96; border-radius: 0 6px 6px 0; }
    .context-snippet.current { border-left-color: var(--accent); background: #fff3ee; }
    .context-snippet small { display: block; color: var(--muted); font: 10px var(--mono); }
    .link-list { display: grid; gap: 6px; margin-bottom: 9px; }
    .manual-link-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 8px; background: #edf6f7; border: 1px solid #c9e0e3; border-radius: 7px; }
    .manual-link-row code { overflow: hidden; color: #285463; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
    .manual-link-form { display: grid; gap: 7px; padding: 9px; background: #f6f2e9; border: 1px solid var(--line); border-radius: 9px; }
    .manual-link-form input, .manual-link-form select { width: 100%; min-height: 33px; padding: 5px 7px; background: #fff; border: 1px solid var(--line-strong); border-radius: 6px; }
    .drawer-toggle-row { display: flex; flex-wrap: wrap; gap: 7px; }
    .image-modal {
      position: fixed;
      inset: 0;
      z-index: 80;
      display: none;
      align-items: center;
      justify-content: center;
      padding: 28px;
      background: rgba(15, 18, 16, .88);
    }
    .image-modal.open { display: flex; }
    .image-modal img { max-width: 96vw; max-height: 92vh; object-fit: contain; border-radius: 7px; box-shadow: 0 20px 60px rgba(0,0,0,.4); }
    .image-modal button { position: fixed; top: 18px; right: 22px; width: 40px; height: 40px; color: #fff; background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.35); border-radius: 50%; font-size: 23px; }
    .toast {
      position: fixed;
      right: 20px;
      bottom: 20px;
      z-index: 100;
      max-width: min(460px, calc(100vw - 40px));
      padding: 10px 13px;
      color: #fff;
      background: #2d3731;
      border: 1px solid rgba(255,255,255,.18);
      border-radius: 9px;
      box-shadow: 0 12px 34px rgba(0,0,0,.25);
      opacity: 0;
      pointer-events: none;
      transform: translateY(10px);
      transition: opacity .18s ease, transform .18s ease;
    }
    .toast.show { opacity: 1; transform: translateY(0); }
    .muted { color: var(--muted); }
    .hidden { display: none !important; }
    @media (max-width: 1280px) {
      .workspace.drawer-open { grid-template-columns: 230px minmax(380px, 1fr) 370px; }
      .top-actions { max-width: 430px; }
      .brand-kicker { display: none; }
    }
    @media (max-width: 1080px) {
      .overview { grid-template-columns: 1fr; }
      .workspace, .workspace.drawer-open { grid-template-columns: 220px minmax(0, 1fr); padding: 0 14px; }
      .detail-drawer { position: static; grid-column: 1 / -1; max-height: none; }
      .topbar { flex-wrap: wrap; }
      .top-summary { order: 3; flex-basis: 100%; }
      .top-actions { max-width: none; }
    }
    @media (max-width: 760px) {
      .overview { padding: 12px 10px 0; }
      .workspace, .workspace.drawer-open { grid-template-columns: 1fr; padding: 0 10px; }
      .filters-panel { position: static; }
      .dimension-strip { grid-template-columns: repeat(5, 130px); }
      .issue-list { grid-template-columns: 1fr; }
      .topbar { padding: 11px 12px; }
      .brand h1 { font-size: 17px; }
      .jump-box { width: 100%; }
      .jump-box input { flex: 1; width: auto; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <div class="brand-kicker">Case Intelligence Workbench · Stage 2</div>
      <h1>__CASE_TITLE__ · 侦查工作台</h1>
    </div>
    <div class="top-summary" id="topSummary"></div>
    <div class="top-actions">
      <button class="btn primary" id="saveStateBtn" type="button">保存回工作台状态</button>
      <button class="btn ghost-light" id="exportStateBtn" type="button">导出标记 JSON</button>
      <button class="btn ghost-light" id="importStateBtn" type="button">导入状态</button>
      <button class="btn ghost-light" id="exportManifestBtn" type="button">导出精简包清单</button>
      <input class="hidden" id="stateFileInput" type="file" accept=".json,application/json">
    </div>
  </header>

  <section class="overview" aria-label="宏观概览">
    <div class="section-card">
      <div class="section-head">
        <h2>宏观时间热力</h2>
        <span class="section-note">按年/月事件密度 · 红色柱表示该月存在红旗 · 点击月份过滤</span>
      </div>
      <div class="dimension-strip" id="dimensionStrip"></div>
      <div class="heatmap-scroll" id="heatmap"></div>
    </div>
    <div class="section-card">
      <div class="section-head">
        <h2>Top 疑似病灶</h2>
        <span class="section-note">按严重度排序 · 点击卡片定位关联证据</span>
      </div>
      <div class="issue-list" id="issueCards"></div>
    </div>
  </section>

  <main class="workspace" id="workspace">
    <aside class="filters-panel" aria-label="筛选条件">
      <h2>时间轴筛选</h2>
      <div class="field">
        <label for="keywordInput">关键词</label>
        <input id="keywordInput" type="search" placeholder="正文、发言人、文件名、批注">
      </div>
      <div class="field">
        <label for="yearSelect">年份</label>
        <select id="yearSelect"></select>
      </div>
      <div class="field">
        <label for="fileTypeSelect">文件类型</label>
        <select id="fileTypeSelect"></select>
      </div>
      <label class="check-row"><input id="onlyFlagInput" type="checkbox"> 仅看红旗事件</label>
      <label class="check-row"><input id="onlyStarInput" type="checkbox"> 仅看星标事件</label>
      <div class="active-month hidden" id="activeMonthBox">
        <span>月份：<b id="activeMonthText"></b></span>
        <button class="btn small" id="clearMonthBtn" type="button">取消</button>
      </div>
      <div class="filter-actions">
        <button class="btn small" id="resetFiltersBtn" type="button">清空筛选</button>
        <button class="btn small" id="showFlaggedBtn" type="button">快速看红旗</button>
      </div>
      <p class="section-note" style="margin:11px 0 0">星标、批注和手动关联会即时保存在本浏览器，并可通过顶部按钮写回案件状态。</p>
    </aside>

    <section class="timeline-panel" aria-label="统一时间轴">
      <div class="timeline-bar">
        <div><strong>主时间轴</strong> <span class="section-note" id="resultCount"></span></div>
        <div class="jump-box">
          <input id="dateJumpInput" type="datetime-local" step="1" aria-label="跳转日期时间">
          <button class="btn small" id="jumpBtn" type="button">快速跳转</button>
        </div>
      </div>
      <div class="timeline" id="timeline"></div>
      <button class="btn load-more hidden" id="loadMoreBtn" type="button">加载更多事件</button>
    </section>

    <aside class="detail-drawer" id="detailDrawer" aria-label="原件预览与操作">
      <div class="drawer-head">
        <div><h2 id="drawerTitle">原件预览</h2><small id="drawerSubtitle"></small></div>
        <button class="drawer-close" id="drawerCloseBtn" type="button" aria-label="关闭详情">×</button>
      </div>
      <div class="drawer-scroll" id="drawerBody"></div>
    </aside>
  </main>

  <div class="image-modal" id="imageModal" role="dialog" aria-modal="true" aria-label="原图放大">
    <img id="modalImage" alt="放大原图">
    <button id="modalCloseBtn" type="button" aria-label="关闭放大图">×</button>
  </div>
  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script type="application/json" id="case-data">__WORKBENCH_DATA_JSON__</script>
  <script>
  (() => {
    "use strict";

    const DATA = JSON.parse(document.getElementById("case-data").textContent);
    const events = DATA.events.map(item => Object.assign({}, item, { jump_anchor: Object.assign({}, item.jump_anchor) }));
    const eventById = new Map(events.map(item => [item.event_id, item]));
    const flags = Array.isArray(DATA.red_flags) ? DATA.red_flags : [];
    const dimensions = Array.isArray(DATA.meta.dimensions) ? DATA.meta.dimensions : [];
    const dimensionById = new Map(dimensions.map(item => [item.id, item]));
    const flagsByEvent = new Map();
    flags.forEach(flag => {
      (flag.related_event_ids || []).forEach(eventId => {
        if (!flagsByEvent.has(eventId)) flagsByEvent.set(eventId, []);
        flagsByEvent.get(eventId).push(flag);
      });
    });

    const severityRank = { high: 0, medium: 1, low: 2 };
    const severityLabel = { high: "高", medium: "中", low: "低" };
    const precisionLabel = { exact: "精确时间", date_only: "仅日期", file_mtime: "文件时间·待核实" };
    const sourceLabel = { chat_docx: "聊天 DOCX", pdf: "PDF", image_ocr: "图片 OCR", video_ocr: "视频帧 OCR", audio: "音频", other: "其他" };
    const imageExtensions = new Set(["jpg", "jpeg", "png", "webp", "bmp", "gif"]);
    const videoExtensions = new Set(["mp4", "mov", "avi", "mkv", "webm"]);
    const contextExtensions = new Set(["docx", "doc", "txt", "md", "rtf", "html", "htm", "csv"]);

    const filters = { keyword: "", year: "", fileType: "", onlyFlag: false, onlyStar: false, month: "" };
    let overrides = {};
    let manualLinks = [];
    let savedAt = "";
    let activeEventId = "";
    let activeFlagId = "";
    let activeLinkedPath = "";
    let visibleLimit = 180;
    let toastTimer = 0;
    let noteTimer = 0;

    const workspace = document.getElementById("workspace");
    const timeline = document.getElementById("timeline");
    const drawerBody = document.getElementById("drawerBody");
    const detailDrawer = document.getElementById("detailDrawer");
    const toast = document.getElementById("toast");

    function esc(value) {
      return String(value ?? "").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
    }

    function hashCode(text) {
      let hash = 2166136261;
      for (let i = 0; i < text.length; i += 1) {
        hash ^= text.charCodeAt(i);
        hash = Math.imul(hash, 16777619);
      }
      return (hash >>> 0).toString(16);
    }

    const storageKey = `casework-stage2:${DATA.meta.case_name}:${hashCode(events.map(item => item.event_id).join("|"))}`;

    function showToast(message) {
      toast.textContent = message;
      toast.classList.add("show");
      window.clearTimeout(toastTimer);
      toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3400);
    }

    function safeRelativeUrl(relativePath, hash = "") {
      const normalized = String(relativePath || "").replace(/\\/g, "/").replace(/^\.\//, "");
      const encoded = normalized.split("/").map(segment => encodeURIComponent(segment)).join("/");
      return `./${encoded}${hash}`;
    }

    function fileExtension(event) {
      const name = String(event.jump_anchor.relative_path || "");
      const leaf = name.split("/").pop() || "";
      const index = leaf.lastIndexOf(".");
      return index >= 0 ? leaf.slice(index + 1).toLowerCase() : "";
    }

    function fileName(event) {
      return String(event.jump_anchor.relative_path || "").split("/").pop() || "未知文件";
    }

    function dimensionOf(id) {
      return dimensionById.get(id) || { name: id, color: "#596579", code: "GEN" };
    }

    function getStar(eventId) {
      const override = overrides[eventId];
      if (override && typeof override.manual_star === "boolean") return override.manual_star;
      const event = eventById.get(eventId);
      return Boolean(event && event.manual_star);
    }

    function getNote(eventId) {
      const override = overrides[eventId];
      if (override && typeof override.manual_note === "string") return override.manual_note;
      const event = eventById.get(eventId);
      return event ? String(event.manual_note || "") : "";
    }

    function normalizeImportedState(payload) {
      if (!payload || typeof payload !== "object" || Array.isArray(payload)) throw new Error("状态文件必须是 JSON 对象");
      const normalizedEvents = {};
      const rawEvents = payload.events && typeof payload.events === "object" ? payload.events : {};
      Object.entries(rawEvents).forEach(([eventId, override]) => {
        if (!/^EV_\d{8}_\d+$/.test(eventId) || !override || typeof override !== "object") throw new Error(`事件 ${eventId} 的批注结构不合法`);
        if (typeof override.manual_star !== "boolean") throw new Error(`事件 ${eventId} 的 manual_star 不合法`);
        if (typeof override.manual_note !== "string") throw new Error(`事件 ${eventId} 的 manual_note 不合法`);
        normalizedEvents[eventId] = { manual_star: override.manual_star, manual_note: override.manual_note };
      });
      const rawLinks = Array.isArray(payload.manual_links) ? payload.manual_links : [];
      const seen = new Set();
      const normalizedLinks = rawLinks.map((link, index) => {
        if (!link || typeof link !== "object") throw new Error(`第 ${index + 1} 条手动关联结构不合法`);
        const path = String(link.relative_path || "").replace(/\\/g, "/").replace(/^\.\//, "");
        if (!path.startsWith("01_raw_evidence/") || path.split("/").some(part => part === ".." || part === "")) throw new Error(`第 ${index + 1} 条手动关联路径越界`);
        if (!link.link_id || seen.has(link.link_id)) throw new Error(`第 ${index + 1} 条手动关联编号缺失或重复`);
        if (!/^EV_\d{8}_\d+$/.test(String(link.event_id || ""))) throw new Error(`第 ${index + 1} 条手动关联的 event_id 不合法`);
        seen.add(link.link_id);
        return {
          link_id: String(link.link_id),
          event_id: String(link.event_id),
          relative_path: `./${path}`,
          location: String(link.location || ""),
          label: String(link.label || ""),
          note: String(link.note || ""),
          created_at: String(link.created_at || "")
        };
      });
      return {
        schema_version: 1,
        case_name: String(payload.case_name || DATA.meta.case_name),
        saved_at: String(payload.saved_at || new Date().toISOString()),
        events: normalizedEvents,
        manual_links: normalizedLinks
      };
    }

    function allEventStates() {
      const result = {};
      events.forEach(event => {
        result[event.event_id] = { manual_star: getStar(event.event_id), manual_note: getNote(event.event_id) };
      });
      return result;
    }

    function statePayload() {
      return {
        schema_version: 1,
        case_name: DATA.meta.case_name,
        saved_at: savedAt || new Date().toISOString(),
        events: allEventStates(),
        manual_links: manualLinks.map(link => Object.assign({}, link))
      };
    }

    function timestampValue(value) {
      const parsed = Date.parse(value || "");
      return Number.isFinite(parsed) ? parsed : 0;
    }

    function applyRuntimeState(state) {
      overrides = {};
      Object.entries(state.events || {}).forEach(([eventId, override]) => {
        overrides[eventId] = { manual_star: Boolean(override.manual_star), manual_note: String(override.manual_note || "") };
      });
      manualLinks = (state.manual_links || []).map(link => Object.assign({}, link));
      savedAt = state.saved_at || new Date().toISOString();
    }

    function persistLocal() {
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(statePayload()));
      } catch (error) {
        showToast("浏览器本地存储空间不足，当前修改尚未自动写入浏览器；请使用“保存回工作台状态”。");
      }
    }

    function touchState() {
      savedAt = new Date().toISOString();
      persistLocal();
    }

    function setStar(eventId, value) {
      const previous = overrides[eventId] || { manual_star: false, manual_note: getNote(eventId) };
      overrides[eventId] = { manual_star: Boolean(value), manual_note: previous.manual_note || "" };
      touchState();
      renderAll();
    }

    function setNote(eventId, value) {
      overrides[eventId] = { manual_star: getStar(eventId), manual_note: String(value || "") };
      touchState();
      renderTopSummary();
      renderTimeline();
      if (activeEventId === eventId) renderDrawer();
    }

    function makeLinkId() {
      if (window.crypto && typeof window.crypto.randomUUID === "function") return `ML_${window.crypto.randomUUID()}`;
      return `ML_${Date.now()}_${Math.random().toString(16).slice(2, 10)}`;
    }

    function addManualLink(eventId, relativePath, location, label, note) {
      const normalized = String(relativePath || "").replace(/\\/g, "/");
      if (!normalized.startsWith("./01_raw_evidence/")) {
        showToast("手动关联只能选择 01_raw_evidence 中的原始文件。");
        return false;
      }
      const duplicate = manualLinks.some(link => link.event_id === eventId && link.relative_path === normalized && link.location === location);
      if (duplicate) {
        showToast("该事件已经关联了相同文件和位置。");
        return false;
      }
      manualLinks.push({
        link_id: makeLinkId(),
        event_id: eventId,
        relative_path: normalized,
        location: String(location || ""),
        label: String(label || ""),
        note: String(note || ""),
        created_at: new Date().toISOString()
      });
      touchState();
      renderAll();
      showToast("已补充手动关联文件。");
      return true;
    }

    function removeManualLink(linkId) {
      manualLinks = manualLinks.filter(link => link.link_id !== linkId);
      if (activeLinkedPath && !manualLinks.some(link => link.relative_path === activeLinkedPath)) activeLinkedPath = "";
      touchState();
      renderAll();
      showToast("已解除手动关联；原始文件未被改动。");
    }

    function downloadJson(filename, payload) {
      const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1200);
    }

    async function saveStateToCase() {
      const payload = statePayload();
      if (typeof window.showDirectoryPicker === "function") {
        try {
          const rootHandle = await window.showDirectoryPicker({ mode: "readwrite" });
          const structured = rootHandle.name === "02_structured_data"
            ? rootHandle
            : await rootHandle.getDirectoryHandle("02_structured_data", { create: true });
          const fileHandle = await structured.getFileHandle("workbench_state.json", { create: true });
          const writable = await fileHandle.createWritable();
          await writable.write(JSON.stringify(payload, null, 2) + "\n");
          await writable.close();
          showToast("已直接写回案件 02_structured_data/workbench_state.json。下次重跑侦查或工作台会自动合并。");
          return;
        } catch (error) {
          if (error && error.name === "AbortError") {
            showToast("已取消目录授权，未写入文件。");
            return;
          }
        }
      }
      downloadJson("workbench_state.json", payload);
      showToast("当前浏览器不能直接写入文件夹，已下载 workbench_state.json；请覆盖案件 02_structured_data/ 中同名文件。");
    }

    function includedCorePaths() {
      const paths = new Set();
      flags.forEach(flag => (flag.related_event_ids || []).forEach(eventId => {
        const event = eventById.get(eventId);
        if (event) paths.add(event.jump_anchor.relative_path);
      }));
      events.forEach(event => {
        if (getStar(event.event_id)) paths.add(event.jump_anchor.relative_path);
      });
      manualLinks.forEach(link => paths.add(link.relative_path));
      if (paths.size === 0) events.forEach(event => paths.add(event.jump_anchor.relative_path));
      return Array.from(paths).sort((a, b) => a.localeCompare(b, "zh-CN"));
    }

    function exportPackageManifest() {
      const corePaths = includedCorePaths();
      const payload = {
        schema_version: 1,
        case_name: DATA.meta.case_name,
        generated_at: new Date().toISOString(),
        package_root: `${DATA.meta.case_name}_精简交付包`,
        included_files: ["案件侦查工作台.html", ...corePaths],
        excluded: [".tmp_cache", "未被红旗、星标或手动关联命中的原始文件"],
        relative_path_note: "HTML 位于交付包根目录，核心原件保持 ./01_raw_evidence/... 相对路径结构。"
      };
      downloadJson(`精简交付包清单_${DATA.meta.case_name}.json`, payload);
      showToast(`已生成精简包清单：1 个 HTML + ${corePaths.length} 个核心原件。`);
    }

    function debounce(fn, delay) {
      let timer = 0;
      return (...args) => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => fn(...args), delay);
      };
    }

    function yearsAvailable() {
      return Array.from(new Set(events.map(event => event.timestamp.slice(0, 4)))).sort();
    }

    function fileTypesAvailable() {
      return Array.from(new Set(events.map(fileExtension).filter(Boolean))).sort();
    }

    function populateSelects() {
      const yearSelect = document.getElementById("yearSelect");
      yearSelect.innerHTML = `<option value="">全部年份</option>${yearsAvailable().map(year => `<option value="${esc(year)}">${esc(year)} 年</option>`).join("")}`;
      const fileSelect = document.getElementById("fileTypeSelect");
      fileSelect.innerHTML = `<option value="">全部文件类型</option>${fileTypesAvailable().map(ext => `<option value="${esc(ext)}">.${esc(ext)}</option>`).join("")}`;
    }

    function renderTopSummary() {
      const starCount = events.filter(event => getStar(event.event_id)).length;
      const highCount = flags.filter(flag => flag.severity === "high").length;
      const noteCount = events.filter(event => getNote(event.event_id).trim()).length;
      const modeLabel = DATA.meta.engine_mode === "hybrid" ? "双引擎" : (DATA.meta.engine_mode === "local_only" ? "本地雷达" : "待侦查");
      document.getElementById("topSummary").innerHTML = `
        <span class="summary-pill">模式 <b>${esc(modeLabel)}</b></span>
        <span class="summary-pill">事件总数 <b>${events.length}</b></span>
        <span class="summary-pill alert">红旗 <b>${flags.length}</b></span>
        <span class="summary-pill alert">高危 <b>${highCount}</b></span>
        <span class="summary-pill">星标 <b>${starCount}</b></span>
        <span class="summary-pill">批注 <b>${noteCount}</b></span>
        <span class="summary-pill">手动关联 <b>${manualLinks.length}</b></span>`;
    }

    function renderDimensionStrip() {
      const counts = new Map(dimensions.map(item => [item.id, 0]));
      flags.forEach(flag => counts.set(flag.dimension, (counts.get(flag.dimension) || 0) + 1));
      document.getElementById("dimensionStrip").innerHTML = dimensions.map(item => `
        <div class="dimension-chip" style="--dimension-color:${esc(item.color || "#596579")}" title="${esc(item.description || "")}">
          <small>${esc(item.code || "")} · ${esc(item.english_name || "")}</small>
          <strong>${esc(item.name)}</strong>
          <b>${counts.get(item.id) || 0}</b>
        </div>`).join("");
    }

    function renderHeatmap() {
      const rows = (DATA.local_radar && Array.isArray(DATA.local_radar.monthly_counts)) ? DATA.local_radar.monthly_counts : [];
      const container = document.getElementById("heatmap");
      if (!rows.length) {
        container.innerHTML = '<div class="empty-state">暂无按月事件数据。请先完成阶段一清洗。</div>';
        return;
      }
      const maxCount = Math.max(1, ...rows.map(row => row.count));
      const flagsByMonth = new Map();
      flags.forEach(flag => {
        const month = String(flag.occurrence_time || "").slice(0, 7);
        flagsByMonth.set(month, (flagsByMonth.get(month) || 0) + 1);
      });
      const yearGroups = new Map();
      rows.forEach(row => {
        const year = row.month.slice(0, 4);
        if (!yearGroups.has(year)) yearGroups.set(year, []);
        yearGroups.get(year).push(row);
      });
      container.innerHTML = Array.from(yearGroups.entries()).map(([year, months]) => `
        <div class="year-group">
          <div class="year-label">${esc(year)}</div>
          ${months.map(row => {
            const count = Number(row.count || 0);
            const flagCount = flagsByMonth.get(row.month) || 0;
            const height = count === 0 ? 2 : Math.max(6, Math.round(count / maxCount * 100));
            const classes = ["month-cell", flagCount ? "has-flags" : "", filters.month === row.month ? "selected" : ""].join(" ");
            return `<button type="button" class="${classes}" data-month="${esc(row.month)}" title="${esc(row.month)}：${count} 条事件，${flagCount} 条红旗，热度 ${row.heat_sum || 0}">
              <div class="month-bar-wrap"><div class="month-bar" style="height:${height}%">${flagCount ? `<span class="flag-dot">${flagCount}</span>` : ""}</div></div>
              <span>${esc(row.month.slice(5))}月 · ${count}</span>
            </button>`;
          }).join("")}
        </div>`).join("");
    }

    function renderIssueCards() {
      const container = document.getElementById("issueCards");
      const ordered = flags.slice().sort((a, b) => {
        const severity = (severityRank[a.severity] ?? 9) - (severityRank[b.severity] ?? 9);
        return severity !== 0 ? severity : String(b.occurrence_time).localeCompare(String(a.occurrence_time));
      }).slice(0, 12);
      if (!ordered.length) {
        const message = (DATA.meta && DATA.meta.engine_message) ? DATA.meta.engine_message : "尚未发现可展示的病灶线索，可先运行菜单 [3] 双引擎侦查。";
        container.innerHTML = `<div class="empty-state">${esc(message)}</div>`;
        return;
      }
      container.innerHTML = ordered.map(flag => {
        const dim = dimensionOf(flag.dimension);
        const active = activeFlagId === flag.flag_id ? "active" : "";
        return `<button type="button" class="issue-card ${active}" data-flag-id="${esc(flag.flag_id)}" style="--dimension-color:${esc(dim.color || "#596579")}">
          <div class="issue-meta"><span>${esc(dim.name)}</span><span class="severity ${esc(flag.severity)}">${esc(severityLabel[flag.severity] || flag.severity)}</span></div>
          <h3>${esc(flag.title)}</h3>
          <p>${esc(flag.summary)}</p>
          <div class="issue-meta"><span>${esc(flag.occurrence_time || "")}</span><span>${(flag.related_event_ids || []).length} 条关联证据</span></div>
        </button>`;
      }).join("");
    }

    function renderTopSummaryTitle() {
      const engineMode = DATA.meta.engine_mode || "not_run";
      const label = engineMode === "hybrid" ? "双引擎完成" : (engineMode === "local_only" ? "本地雷达模式" : "待运行侦查");
      document.title = `${DATA.meta.case_name}｜侦查工作台 · ${label}`;
    }

    function matchesFilters(event) {
      if (filters.year && !event.timestamp.startsWith(filters.year)) return false;
      if (filters.month && !event.timestamp.startsWith(filters.month)) return false;
      if (filters.fileType && fileExtension(event) !== filters.fileType) return false;
      if (filters.onlyFlag && !flagsByEvent.has(event.event_id)) return false;
      if (filters.onlyStar && !getStar(event.event_id)) return false;
      if (filters.keyword) {
        const haystack = [
          event.content,
          event.speaker_or_author,
          event.jump_anchor.relative_path,
          event.jump_anchor.location,
          getNote(event.event_id),
          ...(flagsByEvent.get(event.event_id) || []).map(flag => `${flag.title} ${flag.summary}`)
        ].join("\n").toLocaleLowerCase();
        if (!haystack.includes(filters.keyword.toLocaleLowerCase())) return false;
      }
      return true;
    }

    function filteredEvents() {
      return events.filter(matchesFilters);
    }

    function renderTimeline() {
      const list = filteredEvents();
      document.getElementById("resultCount").textContent = `${list.length} / ${events.length} 条`;
      const page = list.slice(0, visibleLimit);
      if (!page.length) {
        timeline.innerHTML = '<div class="section-card empty-state">没有符合当前条件的事件。请调整关键词、年份、文件类型或红旗筛选。</div>';
      } else {
        timeline.innerHTML = page.map(event => {
          const star = getStar(event.event_id);
          const note = getNote(event.event_id);
          const eventFlags = flagsByEvent.get(event.event_id) || [];
          const links = manualLinks.filter(link => link.event_id === event.event_id);
          const heat = Number((DATA.local_radar && DATA.local_radar.event_heat && DATA.local_radar.event_heat[event.event_id] && DATA.local_radar.event_heat[event.event_id].heat_score) || 0);
          return `<article class="event-card ${activeEventId === event.event_id ? "active" : ""}" data-event-id="${esc(event.event_id)}" tabindex="0">
            <div class="event-topline">
              <span class="badge time">${esc(event.timestamp)}</span>
              <span class="badge ${esc(event.time_precision)}">${esc(precisionLabel[event.time_precision] || event.time_precision)}</span>
              <span class="badge">${esc(sourceLabel[event.source_type] || event.source_type)}</span>
              <span class="badge">${esc(event.jump_anchor.location || "未标注位置")}</span>
              ${heat > 0 ? `<span class="badge">热度 ${heat.toFixed(1)}</span>` : ""}
              ${star ? '<span class="badge star">★ 已星标</span>' : ""}
            </div>
            <h3 class="event-speaker">${esc(event.speaker_or_author || "未知")}</h3>
            <div class="event-file" title="${esc(event.jump_anchor.relative_path)}">${esc(fileName(event))} · ${esc(event.event_id)}</div>
            <div class="event-content">${esc(event.content || "（无文本）")}</div>
            ${(eventFlags.length || links.length) ? `<div class="event-tags">
              ${eventFlags.map(flag => `<span class="flag-tag" style="border-color:${esc(dimensionOf(flag.dimension).color || "#efbdb3")}">${esc(severityLabel[flag.severity] || flag.severity)} · ${esc(flag.title)}</span>`).join("")}
              ${links.map(link => `<span class="flag-tag link-tag">关联 · ${esc(String(link.relative_path).split("/").pop())}</span>`).join("")}
            </div>` : ""}
            ${note ? `<div class="note-preview">律师批注：${esc(note)}</div>` : ""}
            <div class="event-actions">
              <button type="button" class="star-button ${star ? "on" : ""}" data-star-event="${esc(event.event_id)}">${star ? "★ 已星标" : "☆ 星标重要"}</button>
              <span class="section-note">点击卡片查看原件与操作</span>
            </div>
          </article>`;
        }).join("");
      }
      const loadMore = document.getElementById("loadMoreBtn");
      loadMore.classList.toggle("hidden", list.length <= visibleLimit);
      loadMore.textContent = `继续加载（剩余 ${Math.max(0, list.length - visibleLimit)} 条）`;
    }

    function renderFiltersState() {
      document.getElementById("activeMonthBox").classList.toggle("hidden", !filters.month);
      document.getElementById("activeMonthText").textContent = filters.month || "";
      document.getElementById("onlyFlagInput").checked = filters.onlyFlag;
      document.getElementById("onlyStarInput").checked = filters.onlyStar;
      document.getElementById("yearSelect").value = filters.year;
      document.getElementById("fileTypeSelect").value = filters.fileType;
      document.getElementById("keywordInput").value = filters.keyword;
    }

    function clearFilters() {
      filters.keyword = "";
      filters.year = "";
      filters.fileType = "";
      filters.onlyFlag = false;
      filters.onlyStar = false;
      filters.month = "";
      visibleLimit = 180;
      renderFiltersState();
      renderHeatmap();
      renderTimeline();
    }

    function parsePageNumber(location) {
      const matched = String(location || "").match(/第\s*(\d+)\s*页/);
      return matched ? Math.max(1, Number(matched[1])) : 1;
    }

    function parseTimeOffset(location) {
      const matched = String(location || "").match(/(\d{1,3}):(\d{2}):(\d{2})/);
      if (!matched) return 0;
      return Number(matched[1]) * 3600 + Number(matched[2]) * 60 + Number(matched[3]);
    }

    function contextSnippetHtml(event) {
      const sameFile = events.filter(item => item.jump_anchor.relative_path === event.jump_anchor.relative_path);
      const index = sameFile.findIndex(item => item.event_id === event.event_id);
      const selected = sameFile.slice(Math.max(0, index - 2), index + 3);
      return `<div class="context-snippets">${selected.map(item => `
        <div class="context-snippet ${item.event_id === event.event_id ? "current" : ""}">
          <small>${esc(item.timestamp)} · ${esc(item.speaker_or_author)} · ${esc(item.jump_anchor.location)}</small>
          ${esc(item.content || "（无文本）")}
        </div>`).join("")}</div>`;
    }

    function previewHtml(relativePath, location, previewImage, eventForContext) {
      const ext = String(relativePath).split(".").pop().toLowerCase();
      if (imageExtensions.has(ext)) {
        return `<div class="preview-box"><img class="preview-img zoomable" data-zoom-src="${esc(safeRelativeUrl(relativePath))}" src="${esc(safeRelativeUrl(relativePath))}" alt="${esc(relativePath)}" loading="lazy"></div>
          <p class="preview-caption">点击原图可放大查看；文件：${esc(relativePath)}</p>`;
      }
      if (ext === "pdf") {
        const page = parsePageNumber(location);
        return `<div class="preview-box"><iframe class="pdf-frame" title="${esc(relativePath)}" src="${esc(safeRelativeUrl(relativePath, `#page=${page}&view=FitH`))}"></iframe></div>
          <p class="preview-caption">浏览器内嵌预览，建议定位到 <b>第 ${page} 页</b>；部分浏览器可能忽略页码参数，请按抽屉中的事件文本核对。</p>`;
      }
      if (videoExtensions.has(ext)) {
        const seconds = parseTimeOffset(location);
        const frame = previewImage ? `<img class="frame-preview" src="${esc(safeRelativeUrl(previewImage))}" alt="抽帧预览" onerror="this.classList.add('hidden')">` : "";
        return `<div class="preview-box"><video class="video-player" controls preload="metadata" data-video-target="${seconds}" src="${esc(safeRelativeUrl(relativePath, `#t=${seconds}`))}"></video></div>
          <p class="preview-caption">已请求播放器定位到 <b>${esc(location || "00:00:00")}</b>（第 ${seconds} 秒）。精简交付包不含抽帧缓存时，原视频仍可正常播放。</p>${frame}`;
      }
      if (contextExtensions.has(ext) && eventForContext) {
        return `<p class="preview-caption">浏览器不能直接渲染 Word/文本原件，以下展示同一原件的上下文清洗片段。</p>${contextSnippetHtml(eventForContext)}`;
      }
      const context = eventForContext ? contextSnippetHtml(eventForContext) : `<p class="preview-caption">该关联文件仅作为补充原件，当前没有对应文本事件。</p>`;
      return `<p class="preview-caption">此格式不在浏览器原生预览范围内，请打开原始文件：<code>${esc(relativePath)}</code></p>${context}`;
    }

    function renderDrawer() {
      const event = eventById.get(activeEventId);
      if (!event) return;
      const star = getStar(event.event_id);
      const note = getNote(event.event_id);
      const eventFlags = flagsByEvent.get(event.event_id) || [];
      const links = manualLinks.filter(link => link.event_id === event.event_id);
      document.getElementById("drawerTitle").textContent = "原件预览与操作";
      document.getElementById("drawerSubtitle").textContent = `${event.event_id} · ${event.timestamp}`;
      const fileOptions = (DATA.available_files || []).map(item => `<option value="${esc(item.relative_path)}">${esc(item.relative_path.replace(/^\.\//, ""))}</option>`).join("");
      const linkedPreview = activeLinkedPath ? `
        <div class="drawer-block" id="linkedPreviewBlock">
          <h3>手动关联原件预览</h3>
          ${previewHtml(activeLinkedPath, "", "", null)}
        </div>` : "";
      drawerBody.innerHTML = `
        <div class="drawer-block">
          <h3>事件文本</h3>
          <div class="event-topline">
            <span class="badge time">${esc(event.timestamp)}</span>
            <span class="badge ${esc(event.time_precision)}">${esc(precisionLabel[event.time_precision] || event.time_precision)}</span>
            <span class="badge">${esc(event.speaker_or_author)}</span>
          </div>
          <div class="drawer-content">${esc(event.content || "（无文本）")}</div>
          <div class="event-file" style="margin-top:7px">${esc(event.jump_anchor.relative_path)} · ${esc(event.jump_anchor.location)}</div>
        </div>
        ${eventFlags.length ? `<div class="drawer-block"><h3>关联红旗</h3><div class="link-list">${eventFlags.map(flag => `
          <div class="manual-link-row" style="background:#fff2ee;border-color:#edc2ba;display:block">
            <span class="severity ${esc(flag.severity)}">${esc(severityLabel[flag.severity] || flag.severity)}</span>
            <b>${esc(flag.title)}</b>
            <div class="section-note">${esc(flag.summary)}</div>
            <div class="section-note">${esc(flag.legal_risk_note)}</div>
          </div>`).join("")}</div></div>` : ""}
        <div class="drawer-block">
          <h3>原始证据预览</h3>
          ${previewHtml(event.jump_anchor.relative_path, event.jump_anchor.location, event.jump_anchor.preview_image, event)}
        </div>
        ${linkedPreview}
        <div class="drawer-block">
          <h3>人工标记</h3>
          <div class="drawer-toggle-row" style="margin-bottom:8px">
            <button type="button" class="star-button ${star ? "on" : ""}" data-drawer-star="${esc(event.event_id)}">${star ? "★ 已星标重要" : "☆ 星标重要"}</button>
          </div>
          <label class="field"><span>律师批注</span>
            <textarea id="drawerNoteInput" placeholder="记录证据疑点、核验方向或待补材料">${esc(note)}</textarea>
          </label>
          <button type="button" class="btn primary" id="saveNoteBtn">保存批注</button>
        </div>
        <div class="drawer-block">
          <h3>手动关联文件（${links.length}）</h3>
          <div class="link-list">${links.length ? links.map(link => `
            <div class="manual-link-row">
              <div style="min-width:0"><code title="${esc(link.relative_path)}">${esc(link.label || link.relative_path)}</code>
                <div class="section-note">${esc(link.note || link.location || "手动补充关联")}</div></div>
              <div class="drawer-toggle-row">
                <button type="button" class="btn small" data-preview-link="${esc(link.relative_path)}">预览</button>
                <button type="button" class="btn small danger" data-remove-link="${esc(link.link_id)}">解除</button>
              </div>
            </div>`).join("") : '<span class="section-note">当前事件暂未手动关联其他文件。</span>'}</div>
          <div class="manual-link-form">
            <select id="linkFileSelect" aria-label="要关联的原始文件">${fileOptions || '<option value="">暂无可选原始文件</option>'}</select>
            <input id="linkLocationInput" type="text" placeholder="位置（可选，如 第3页 / 00:01:20）">
            <input id="linkLabelInput" type="text" placeholder="标签（可选，如 付款凭证）">
            <input id="linkNoteInput" type="text" placeholder="关联说明（可选）">
            <button type="button" class="btn small primary" id="addLinkBtn">补充关联文件</button>
          </div>
        </div>`;
      const noteInput = document.getElementById("drawerNoteInput");
      if (noteInput) {
        noteInput.addEventListener("input", () => {
          window.clearTimeout(noteTimer);
          noteTimer = window.setTimeout(() => {
            overrides[event.event_id] = { manual_star: getStar(event.event_id), manual_note: noteInput.value };
            touchState();
          }, 300);
        });
      }
      initializeVideoPlayback();
    }

    function initializeVideoPlayback() {
      window.setTimeout(() => {
        drawerBody.querySelectorAll("video[data-video-target]").forEach(video => {
          const target = Number(video.dataset.videoTarget || 0);
          const seek = () => {
            try {
              const maxTime = Number.isFinite(video.duration) ? Math.max(0, video.duration - 0.15) : target;
              video.currentTime = Math.min(target, maxTime);
            } catch (error) {
              video.currentTime = 0;
            }
          };
          if (video.readyState >= 1) seek();
          else video.addEventListener("loadedmetadata", seek, { once: true });
        });
      }, 30);
    }

    function openEvent(eventId) {
      const event = eventById.get(eventId);
      if (!event) return;
      activeEventId = eventId;
      activeLinkedPath = "";
      workspace.classList.add("drawer-open");
      renderTimeline();
      renderDrawer();
      detailDrawer.scrollTop = 0;
    }

    function closeDrawer() {
      workspace.classList.remove("drawer-open");
      activeEventId = "";
      activeLinkedPath = "";
      renderTimeline();
    }

    function scrollToEvent(eventId, openDrawer = true) {
      const index = events.findIndex(item => item.event_id === eventId);
      if (index < 0) return;
      let list = filteredEvents();
      if (!list.some(item => item.event_id === eventId)) {
        clearFilters();
        list = filteredEvents();
      }
      const filteredIndex = list.findIndex(item => item.event_id === eventId);
      if (filteredIndex >= visibleLimit) {
        visibleLimit = filteredIndex + 20;
        renderTimeline();
      }
      if (openDrawer) openEvent(eventId);
      window.requestAnimationFrame(() => {
        const card = timeline.querySelector(`[data-event-id="${window.CSS && CSS.escape ? CSS.escape(eventId) : eventId}"]`);
        if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }

    function jumpToDateTime() {
      const raw = document.getElementById("dateJumpInput").value;
      if (!raw) {
        showToast("请先选择要跳转的日期时间。");
        return;
      }
      const target = new Date(raw).getTime();
      if (!Number.isFinite(target)) {
        showToast("日期时间格式无法识别。");
        return;
      }
      const found = events.find(event => new Date(event.timestamp.replace(" ", "T")).getTime() >= target);
      const targetEvent = found || events[events.length - 1];
      if (targetEvent) scrollToEvent(targetEvent.event_id, true);
      else showToast("当前时间轴没有事件。");
    }

    function renderAll() {
      renderTopSummary();
      renderDimensionStrip();
      renderHeatmap();
      renderIssueCards();
      renderFiltersState();
      renderTimeline();
      if (activeEventId && workspace.classList.contains("drawer-open")) renderDrawer();
    }

    document.addEventListener("click", event => {
      const starButton = event.target.closest("[data-star-event]");
      if (starButton) {
        event.stopPropagation();
        const eventId = starButton.dataset.starEvent;
        setStar(eventId, !getStar(eventId));
        return;
      }
      const drawerStar = event.target.closest("[data-drawer-star]");
      if (drawerStar) {
        const eventId = drawerStar.dataset.drawerStar;
        setStar(eventId, !getStar(eventId));
        return;
      }
      const monthButton = event.target.closest("[data-month]");
      if (monthButton) {
        filters.month = filters.month === monthButton.dataset.month ? "" : monthButton.dataset.month;
        visibleLimit = 180;
        renderHeatmap();
        renderFiltersState();
        renderTimeline();
        return;
      }
      const flagCard = event.target.closest("[data-flag-id]");
      if (flagCard) {
        const flag = flags.find(item => item.flag_id === flagCard.dataset.flagId);
        if (flag && flag.related_event_ids && flag.related_event_ids.length) {
          activeFlagId = flag.flag_id;
          renderIssueCards();
          scrollToEvent(flag.related_event_ids[0], true);
        }
        return;
      }
      const zoomTarget = event.target.closest(".zoomable");
      if (zoomTarget) {
        event.stopPropagation();
        document.getElementById("modalImage").src = zoomTarget.dataset.zoomSrc || zoomTarget.src;
        document.getElementById("imageModal").classList.add("open");
        return;
      }
      const removeLinkButton = event.target.closest("[data-remove-link]");
      if (removeLinkButton) {
        removeManualLink(removeLinkButton.dataset.removeLink);
        return;
      }
      const previewLinkButton = event.target.closest("[data-preview-link]");
      if (previewLinkButton) {
        activeLinkedPath = previewLinkButton.dataset.previewLink;
        renderDrawer();
        window.setTimeout(() => document.getElementById("linkedPreviewBlock")?.scrollIntoView({ behavior: "smooth", block: "start" }), 40);
        return;
      }
      const saveNoteButton = event.target.closest("#saveNoteBtn");
      if (saveNoteButton) {
        const input = document.getElementById("drawerNoteInput");
        if (input && activeEventId) {
          setNote(activeEventId, input.value);
          showToast("批注已保存到当前工作台状态。");
        }
        return;
      }
      const addLinkButton = event.target.closest("#addLinkBtn");
      if (addLinkButton) {
        const pathSelect = document.getElementById("linkFileSelect");
        const path = pathSelect ? pathSelect.value : "";
        if (!activeEventId || !path) {
          showToast("请选择要关联的原始文件。");
          return;
        }
        addManualLink(
          activeEventId,
          path,
          document.getElementById("linkLocationInput").value.trim(),
          document.getElementById("linkLabelInput").value.trim(),
          document.getElementById("linkNoteInput").value.trim()
        );
        return;
      }
      const eventCard = event.target.closest("[data-event-id]");
      if (eventCard) {
        openEvent(eventCard.dataset.eventId);
      }
    });

    timeline.addEventListener("keydown", event => {
      if ((event.key === "Enter" || event.key === " ") && event.target.matches("[data-event-id]")) {
        event.preventDefault();
        openEvent(event.target.dataset.eventId);
      }
    });

    document.getElementById("drawerCloseBtn").addEventListener("click", closeDrawer);
    document.getElementById("saveStateBtn").addEventListener("click", saveStateToCase);
    document.getElementById("exportStateBtn").addEventListener("click", () => {
      downloadJson("workbench_state.json", statePayload());
      showToast("已导出 workbench_state.json。");
    });
    document.getElementById("exportManifestBtn").addEventListener("click", exportPackageManifest);
    document.getElementById("importStateBtn").addEventListener("click", () => document.getElementById("stateFileInput").click());
    document.getElementById("stateFileInput").addEventListener("change", async event => {
      const file = event.target.files && event.target.files[0];
      if (!file) return;
      try {
        const payload = JSON.parse(await file.text());
        const imported = normalizeImportedState(payload);
        imported.saved_at = new Date().toISOString();
        applyRuntimeState(imported);
        persistLocal();
        renderAll();
        showToast(`已导入 ${Object.keys(imported.events).length} 条标记与 ${imported.manual_links.length} 条手动关联。`);
      } catch (error) {
        showToast(`导入失败：${error.message || "状态文件无法识别"}`);
      }
      event.target.value = "";
    });

    document.getElementById("keywordInput").addEventListener("input", debounce(event => {
      filters.keyword = event.target.value.trim();
      visibleLimit = 180;
      renderTimeline();
    }, 160));
    document.getElementById("yearSelect").addEventListener("change", event => {
      filters.year = event.target.value;
      visibleLimit = 180;
      renderTimeline();
    });
    document.getElementById("fileTypeSelect").addEventListener("change", event => {
      filters.fileType = event.target.value;
      visibleLimit = 180;
      renderTimeline();
    });
    document.getElementById("onlyFlagInput").addEventListener("change", event => {
      filters.onlyFlag = event.target.checked;
      visibleLimit = 180;
      renderTimeline();
    });
    document.getElementById("onlyStarInput").addEventListener("change", event => {
      filters.onlyStar = event.target.checked;
      visibleLimit = 180;
      renderTimeline();
    });
    document.getElementById("clearMonthBtn").addEventListener("click", () => {
      filters.month = "";
      renderHeatmap();
      renderFiltersState();
      renderTimeline();
    });
    document.getElementById("resetFiltersBtn").addEventListener("click", clearFilters);
    document.getElementById("showFlaggedBtn").addEventListener("click", () => {
      clearFilters();
      filters.onlyFlag = true;
      renderFiltersState();
      renderTimeline();
    });
    document.getElementById("jumpBtn").addEventListener("click", jumpToDateTime);
    document.getElementById("loadMoreBtn").addEventListener("click", () => {
      visibleLimit += 180;
      renderTimeline();
    });
    document.getElementById("modalCloseBtn").addEventListener("click", () => document.getElementById("imageModal").classList.remove("open"));
    document.getElementById("imageModal").addEventListener("click", event => {
      if (event.target.id === "imageModal") event.currentTarget.classList.remove("open");
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape") {
        document.getElementById("imageModal").classList.remove("open");
        if (workspace.classList.contains("drawer-open")) closeDrawer();
      }
    });

    function initializeState() {
      const embedded = normalizeImportedState(DATA.initial_state || {});
      let selected = embedded;
      try {
        const localRaw = window.localStorage.getItem(storageKey);
        if (localRaw) {
          const local = normalizeImportedState(JSON.parse(localRaw));
          if (timestampValue(local.saved_at) > timestampValue(embedded.saved_at)) selected = local;
        }
      } catch (error) {
        showToast("浏览器中的旧缓存无法读取，已使用工作台内嵌状态。");
      }
      applyRuntimeState(selected);
    }

    initializeState();
    populateSelects();
    renderTopSummaryTitle();
    renderAll();
  })();
  </script>
</body>
</html>
"""
