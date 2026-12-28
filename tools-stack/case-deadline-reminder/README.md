# 案件期限提醒（CaseDeadlineReminder）

轻量、极简、长期稳定可靠的跨平台桌面端案件期限提醒工具，支持 **macOS** 与 **Windows**。
本地离线即可完成材料解析、日期抓取、期限推演与强置顶提醒；可选接入任意 OpenAI 兼容大模型 API 做增强提取（失败自动无感降级），也可选同步发送个人邮件提醒（QQ / 163 邮箱），每次发送留痕可查。

> ⚠️ **重要提示**：本工具内置规则推演出的所有截止日、提醒节点均为**建议值，需人工确认**，不构成法律意见。请务必结合原始材料与现行法律规定核对。

---

## 一、核心特性

- **三页极简界面**：导入核对 / 提醒看板 / 设置与规则。
- **Gemini 极简高级风格 · 浅色 / 深色双主题（v1.2.0）**：默认「跟随系统」，可在设置页顶部「外观主题」选择 跟随系统 / 浅色 / 深色，或点击顶部栏右侧太阳 / 月亮按钮一键切换；主窗口、提醒看板、强置顶弹窗、启动检查弹窗、托盘预览菜单、日期日历弹窗同步即时生效，无需重启，选择保存在本机。浅色采用温润纸感（画布 `#F8FAFD` / 容器 `#F0F4F9` / 卡片 `#FFFFFF` / 选中 `#D3E3FD` / 强调 `#0B57D0`），深色采用温润深炭灰（画布 `#131314` / 容器与卡片 `#1E1F20` / 悬停 `#282A2C` / 选中 `#004A77` / 强调 `#A8C7FA`）；统一圆角语言（弹窗与主容器 16px、内容卡片与预览框 12px、输入框与普通按钮 8px、导航 Tab / 状态标签 / 主按钮胶囊形 16px），色阶分层替代厚重边框与投影。
- **新版极简线性图标（v1.2.0）**：重新绘制的圆角日历 + 时钟应用图标（`assets/app.png` / `app.icns` / `app.ico`），以及上传、核对、看板、设置、删除、清空、搜索、日历、时钟、主题、托盘、箭头、预览原文、复制、打开原文件等 23 个 1.5px 圆头线性 SVG 图标（`assets/icons/`），图标随主题着色（浅色 `#444746` / 激活 `#0B57D0`，深色 `#C4C7C5` / 激活 `#A8C7FA`）。
- **点击展开日历（v1.2.0）**：基准日期、自定义提醒日期时间全部改为「点击输入框或右侧日历图标即展开主题化日历」，滚轮不会误改数值；日历隐藏左侧周数列、今天以细描边圆环高亮、选中日期为强调色圆形胶囊、周末与非本月日期以克制色彩区分；自定义提醒提供 `09:00` / `14:00` / `17:30` 快捷时刻按钮。
- **原文预览（v1.2.0）**：左侧每条日期卡片提供 `预览原文` 按钮，只读弹窗完整展示日期前后约 150 字（整体约 200–300 字、按句读对齐）的扩展上下文并高亮目标日期，支持 `复制原文` 与 `打开原文件`。
- **材料解析**：拖拽或点击选择 `.pdf`、`.docx`、`.jpg`、`.jpeg`、`.png`。
  - 原生 PDF：`pymupdf` 直接提取文本；某页有效字符过少时自动判定为扫描件，渲染为图像后调用 `rapidocr_onnxruntime` 本地 OCR。
  - Word：`python-docx` 提取段落、表格、页眉页脚。
  - 图片：`RapidOCR` 本地识别（模型已随包分发，离线可用）。
- **日期抓取**：支持 `YYYY年M月D日`、`YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`、中文大写（如 `二〇二六年十二月二十一日`、`贰零贰陆年壹拾贰月贰拾壹日`），并截取日期前后各约 30 字原文上下文，在卡片中高亮日期。
- **可选大模型增强**：设置页配置 Base URL / API Key / Model，仅发送提取出的纯文本，要求返回严格 JSON 数组；未配置、断网、超时（15 秒）或解析失败时自动降级，并在界面提示“已使用本地规则提取”。
- **内置规则库**：8 条默认规则，支持在界面增删改与恢复默认；所有推演结果均标注“建议值，需人工确认”。
- **强置顶提醒弹窗**：逾期深红、今日/1 天内红、3 天内橙、7 天内黄；带提示音；不可通过关闭按钮、Esc 或 Alt+F4 忽略，必须点击：
  - `标记已完成`
  - `延后 1 小时`
  - `延后 1 天`
  - `定位查看原文`（打开主界面对应事项并展示原文依据）
- **多条到期提醒排队弹窗**：同一时刻有多条（≥2 条）提醒到期时不再叠弹多个窗口，而是进入**同一个弹窗队列**：顶部显示「待处理提醒 1 / N」，可用「◀ 上一条 / 下一条 ▶」切换；处理完当前条（完成 / 延后）后自动切到下一条，全部处理完毕窗口自动关闭；队列处理期间新到期的提醒会追加到同一队列。
- **后台监控**：每 30 秒轮询一次；额外通过墙钟心跳检测电脑休眠唤醒（间隔超过 15 秒即判定为唤醒），唤醒或启动后立即补检所有错过的提醒；同一事项只弹一个窗，不重复打扰。
- **托盘常驻与待办预览**：关闭主窗口默认隐藏到系统托盘 / 菜单栏并弹出一次轻提示；仅托盘菜单「退出程序」真正结束进程。
  - 后台运行时点击托盘 / 菜单栏图标直接弹出紧凑的待办预览菜单：顶部显示「逾期 X 条 · 今日 X 条 · 7日内 X 条」，列出最紧迫的前 6 条未完成提醒（状态色圆点、案件简称、事项、截止日期与剩余/逾期天数），点击任意一条可直达「提醒看板」定位并高亮该事项；底部保留「打开主界面」「导入新材料」「退出程序」。
  - 托盘 Tooltip 同步更新统计；存在逾期或今日待办时在托盘图标右上角显示数量角标，macOS 同时更新 Dock 角标（不支持的平台静默降级）。
- **预计提醒时间预览**：导入核对右侧表单（含手动新建 / 编辑弹窗）新增预览框，随基准日期、规则、提前天数、自定义时间实时重算，按时间升序去重展示，如 `2027-01-02 09:00（截止当天）`；已过节点按真实调度策略**精确标注**——提前节点 / 自定义时间已过显示「（已过，将跳过）」，截止当天已过 09:00 显示「（已过 09:00，保存后将立即提醒）」，截止日已过显示「（截止日已过，保存后将立即提醒）」；未选任何时间显示空状态引导。
- **法定节假日顺延提示（2025–2027）**：内置国务院办公厅 2025 / 2026 / 2027 年法定节假日与调休上班安排；截止日落在周末或法定休假日时**不自动改写**，而是显示「提示：原届满日为周六/法定休假日，建议顺延至 YYYY-MM-DD（周X），请人工确认」并提供「一键顺延」按钮，由律师主动点击确认后才更新截止日（并保留人工确认记录，编辑时不会被静默改回）；未内置节假日数据的年份仅按周末判断并在提示中标注。
- **启动权限检测与引导**：每次启动检测开机自启（校验启动项是否指向当前程序路径）与系统通知权限（macOS 标记为待确认，Windows 读取通知总开关）；两项均已开启时静默放行，否则弹出简洁引导对话框，支持「一键开启」开机自启、「打开系统设置」直达通知设置，以及「本次环境不再主动提示」（保存在 `config.json` 的 `permission_prompt_suppressed`）。
- **单实例锁**：重复启动不会产生多个进程或重复弹窗，而是唤醒已运行实例的主界面。
- **个人邮件提醒（v1.5，可选）**：仅保留 **QQ 邮箱**（`smtp.qq.com:465`）与 **163 邮箱**（`smtp.163.com:465`）两个预设（SSL/TLS，默认**自发自收**，发件箱 = 收件箱），界面只需选择邮箱类型、填写邮箱地址与网页版生成的 SMTP 授权码。到达提醒时间点时先弹出本地强置顶弹窗与提示音，再由**后台线程**（`timeout=15` 秒）异步发信，断网 / 超时 / 授权码错误都不会阻塞弹窗与后台监控；默认开启「邮件仅发送摘要」脱敏模式（只含案件名称、事项标题、截止日期、剩余/逾期天数与「建议值，请结合原始材料人工确认」，不含原文摘录与敏感备注）；按 `reminder_id + node_key` 去重，延后 / 重启后补检不重复发送；SMTP 授权码仅保存在本机 `config.json`，`.zip` 备份自动排除；设置页卡片标题栏内置 **[使用教程]** 只读弹窗（功能说明、QQ / 163 授权码开启与填写、断网或失败处理三部分）。
- **邮件发送痕迹记录（v1.5）**：新增 `email_logs` 表（`db.py` 平滑迁移至 `SCHEMA_VERSION = 3`：`reminder_tasks` 增加邮件去重列 + 新建 `email_logs` 表）记录每次提醒邮件 / 测试邮件的发送结果——**已发送 / 未发送(失败) / 已跳过**（未开启总开关、配置不完整、节点已发送过等），只保存标题与摘要字段，**绝不写入 SMTP 授权码、API Key、原文摘录与敏感备注**；设置页卡片标题栏 **[发送记录]** 打开独立弹窗：顶部统计胶囊、状态筛选分段、关键词搜索、7 列记录表格（状态 / 触发时间 / 案件·事项 / 收件邮箱 / 模式 / 说明·失败原因 / 操作）、失败记录行内 **[重试发送]**（后台线程，成功同步提醒节点状态）、双击查看单条详情、[刷新] / [导出 CSV]（UTF-8 带 BOM）/ [清理旧记录]（30 天前、90 天前或全部，二次确认）。`[使用教程]` 与 `[发送记录]` 弹窗均随浅色 / 深色主题自动适配。
- **数据安全**：SQLite 单文件数据库固定存放在 `~/CaseDeadlineReminder/data.db`，替换程序或升级版本不会丢失历史数据；支持**一键备份完整快照**（`.zip`，内含 `data.db` + `rules.json` + 可选脱敏 `config.json`，**默认不含明文 API Key 与 SMTP 授权码**，界面提示「备份文件不含 API Key，可安全迁移；同样不含 SMTP 授权码」）；「从备份恢复」同时兼容新版 `.zip` 快照与旧版 `.db` 备份，恢复前自动校验并创建回滚备份，恢复快照内的配置时不会覆盖本机已有 API Key。
- **可观测性**：滚动日志 `~/CaseDeadlineReminder/app.log`（单文件 2 MB，保留 3 个历史）；文档解析失败、网络 API 报错只记录日志并温和提示，不影响主程序或后台监控。

---

## 二、目录结构

```text
CaseDeadlineReminder/
├── main.py                  # 程序入口：单实例锁、异常兜底、本地唤醒服务、启动托盘与主窗口
├── config.py                # 路径管理、配置读写、滚动日志、跨平台开机自启
├── db.py                    # SQLite 初始化/迁移、提醒 CRUD、提醒任务调度、备份/恢复
├── rules.py                 # 法定期限规则库（JSON 持久化，支持增删改）
├── extractor.py             # PDF/DOCX/图片文本提取 + 正则日期抓取 + 可选 OpenAI 兼容 API 增强
├── notifier.py              # 每 30 秒轮询 + 休眠唤醒补检 + 提醒状态流转
├── mailer.py                # 个人邮件提醒：QQ / 163 预设、摘要/完整正文、后台异步发送、发送留痕与失败重试
├── ui/
│   ├── __init__.py
│   ├── main_window.py       # 主窗口：导航、外观主题切换、托盘、提醒调度与弹窗队列（组合三个 Tab Mixin）
│   ├── theme.py             # 双主题设计系统：ThemeTokens（Gemini 浅色/深色）、QSS 模板、日历胶囊委托、图标渲染、主题事件总线
│   ├── date_inputs.py       # 日期/时间输入控件：点击展开主题化日历、拦截滚轮误触
│   ├── common.py            # 公共常量、全局样式 MAIN_QSS（由 theme.build_main_qss 生成）与通用小工具
│   ├── import_tab.py        # Tab 1 导入核对（拖拽上传、日期卡片、确认表单、提醒预览）
│   ├── board_tab.py         # Tab 2 提醒看板（筛选、表格操作、编辑对话框、导出）
│   ├── settings_tab.py      # Tab 3 设置与规则（启动/提醒、备份恢复、大模型、邮件提醒与使用教程、规则库）
│   ├── email_log_dialog.py  # 「邮件发送记录」弹窗（统计胶囊、筛选搜索、失败重试、详情、CSV 导出、清理旧记录）
│   ├── alert_popup.py       # 强置顶提醒弹窗（Always on Top + 提示音 + 多提醒排队切换）
│   ├── permission_dialog.py # 启动引导授权对话框（开机自启 / 通知权限）
│   └── tray.py              # 系统托盘 / 菜单栏图标、待办预览菜单与角标
├── self_check.py            # 自检脚本（规则/数据库/日期提取/OCR/大模型降级/邮件提醒与发送记录，342 项）
├── requirements.txt
├── build_mac.sh             # macOS .app 打包脚本（PyInstaller）
├── build_windows.bat        # Windows 一键打包脚本（PyInstaller + Inno Setup 安装包）
├── installer.iss            # Inno Setup 6 安装包脚本（由 build_windows.bat 调用）
├── scripts/
│   └── generate_icons.py    # 可重复运行：绘制并导出应用图标（png/icns/ico）与线性 SVG 图标
├── assets/
│   ├── app.png              # 应用主图标 1024×1024（界面 / 托盘 / 文档共用）
│   ├── app.icns             # macOS 应用图标（build_mac.sh 使用）
│   ├── app.ico              # Windows 应用与安装程序图标（build_windows.bat / installer.iss 使用）
│   └── icons/               # 23 个 24×24 线性 SVG 图标（1.5px 圆头描边；含主题预着色 check-*/calendar-* 图标）
├── docs/
│   ├── 案件期限提醒-操作指南.pdf            # 图文操作指南（安装 + 功能截图 + 邮件提醒 + 双主题，13 页）
│   ├── 案件期限提醒-操作指南.html           # 同内容单文件网页版（图片已内嵌）
│   ├── 安装步骤-先看这里.txt                # Windows 套件内的一页式打包 / 安装说明
│   └── CaseDeadlineReminder-使用说明.pdf   # Windows 版详细使用说明（随安装包分发）
├── output/                  # 交付物（Windows 打包套件 zip 等）
└── README.md
```

运行后用户数据目录（不在项目目录内，升级替换程序不受影响）：

```text
~/CaseDeadlineReminder/
├── data.db                  # SQLite 数据库（WAL 模式）
├── rules.json               # 规则库
├── config.json              # 设置（含大模型 API Key 与 SMTP 授权码，仅保存在本机）
├── app.log                  # 滚动日志
├── app.lock                 # 单实例锁
└── backups/                 # 一键备份快照与恢复前自动回滚备份
    ├── snapshot-YYYYMMDD-HHMMSS.zip          # 新版完整快照（data.db + rules.json + 可选脱敏 config.json）
    └── data-backup-YYYYMMDD-HHMMSS.db        # 恢复前自动生成的数据库回滚备份（兼容旧版）
```

> 开发/测试时可通过环境变量 `CDR_DATA_DIR=/some/tmp/dir` 临时覆盖数据目录；正常使用请勿设置。

---

## 三、环境要求与快速开始

- Python **3.13**（项目使用独立的 `.venv`，不污染系统全局环境）
- macOS 12+ 或 Windows 10/11

### 1. 创建虚拟环境并安装依赖

```bash
cd CaseDeadlineReminder
python3.13 -m venv .venv

# macOS / Linux
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

# Windows
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> 说明：`rapidocr-onnxruntime` 当前最新版本为 `1.2.3`，在 Python 3.13 下可正常安装并运行；`requirements.txt` 已固定该版本。

### 2. 运行程序

```bash
# macOS / Linux
.venv/bin/python main.py

# Windows
.venv\Scripts\python.exe main.py
```

后台静默启动（开机自启使用同一参数）：

```bash
.venv/bin/python main.py --minimized
```

### 3. 运行自检

```bash
.venv/bin/python self_check.py
```

自检使用临时数据目录，不会触碰真实的 `~/CaseDeadlineReminder/data.db`；覆盖 254 项检查（规则计算、节假日与顺延建议、数据库读写与调度、`.zip` 快照备份与旧 `.db` 恢复兼容、正则日期与上下文截取、PDF/DOCX/扫描件 OCR、大模型成功与失败降级、配置与自启命令生成、提醒时间预览排序去重与精确过期标注、托盘预览排序与空状态、启动权限检测与引导分支、主窗口三个 Tab Mixin 拆分组合、离屏实例化、日期卡片直删与清空列表联动、日期卡片新建时按规则推演截止日、预览框实时刷新与看板定位、多条提醒排队弹窗与 980×600 小屏布局、浅/深 ThemeTokens 必需键与色值合法性、双主题 QSS 覆盖主窗口 / 胶囊 Tab / 卡片 / 输入框 / 表格 / QCalendarWidget / 滚动条、主题配置读写持久化、图标资源存在与可加载、深浅主题图标渲染差异、设置页分段控件与导航栏按钮切换、已打开弹窗 / 托盘菜单即时换肤、看板等宽数字字体、macOS Dock 图标不被运行时覆盖、点击展开日历与滚轮拦截、快捷时刻、原文预览与扩展上下文、日期卡片语义色条与干扰日期弱化、截止日期高光卡片与预览状态胶囊）。

---

## 四、使用说明

> 快速图文上手（安装步骤、各功能页面截图标注）见 `docs/案件期限提醒-操作指南.pdf`；下面为完整文字说明。

### Tab 1 · 导入核对

1. 将材料拖入顶部区域，或点击区域选择文件；也支持点击「手动新建」直接填写。
2. 解析在后台线程执行，不阻塞界面。完成后顶部状态条会显示：
   - `已使用本地规则提取 · 识别到 N 个日期 · 引擎：…`
   - 若大模型生效：`已使用大模型增强提取`
   - 若解析失败：红色提示，可直接重试或手动新建。
3. 左侧为提取到的日期卡片（日期、建议事件、建议规则、高亮原文片段、来源标签）；点击卡片自动填入右侧表单。
   - 每张卡片右上角有 `×` 按钮（Tooltip「移除此条日期」），无需先选中即可直接剔除干扰日期；删除当前选中项会自动选中下一条（末条则选上一条）并刷新表单，删空后自动清空右侧表单并显示空状态提示。
   - 列表标题右侧「清空列表」可一次性重置全部待核对日期（带二次确认，不影响已加入看板的提醒）。
5. 右侧表单底部「预计提醒时间预览」实时列出全部触发时间（升序、去重）；已过节点按真实调度策略精确标注（「（已过，将跳过）」/「（已过 09:00，保存后将立即提醒）」/「（截止日已过，保存后将立即提醒）」）；未勾选任何提醒时间时显示空状态引导。
4. 右侧确认表单：
   - 案件名称、事件标题、基准日期；
   - 套用规则下拉框；一审判决 / 裁定规则会显示「适用涉外 30 日宽展期」选项；
   - 截止日期自动推演并显示「建议值，需人工确认」；若落在周末或法定休假日，会提示建议顺延日期并提供「一键顺延」按钮（不自动改写，需人工确认）；
   - 提前提醒天数勾选（默认按规则带入；0 即“当天”）；
   - 自定义提醒时间点（可添加多个，精确到分钟）；
   - 备注。
5. 点击「确认加入提醒」后加入看板，卡片标记“已加入”。若提醒时间已到（例如当天节点已过 09:00），会立即触发强置顶弹窗；多条同时到期时进入同一弹窗队列，可左右切换逐条处理。

**提醒时间规则**：提前天数节点默认在当天 **09:00** 触发；当天节点若已过 09:00 则立即触发；已过去的提前节点不会补弹；自定义提醒时间点若已过去会被忽略。截止日已过且无任何待触发任务时，会立即补一条逾期提醒。

### Tab 2 · 提醒看板

- 快捷筛选：`逾期` / `今日` / `7日内` / `全部待办` / `已完成`（均带数量）。
- 搜索框：按案件名称、事项、备注、规则名称、原文依据搜索。
- 列表列：紧急度色条与标签、案件名称、事项、截止日期、剩余、下次提醒（无后续节点时显示 `—`，悬停提示「无后续提醒」）、操作。
  - 紧急度：逾期深红、今日/1 天内红、3 天内橙、7 天内黄、7 天以上蓝。
  - 行内操作：`完成`（已完成行为`恢复`）/ `编辑` / `删除`；双击行也可编辑。
- 导出（按当前筛选与搜索结果）：
  - `导出 CSV`：UTF-8 with BOM，可直接用 Excel 打开。
  - `导出 HTML 进度表`：自包含单页 HTML，含统计卡片、表格与打印样式，导出后自动用默认浏览器打开，可 `Ctrl/Cmd + P` 打印归档。

### Tab 3 · 设置与规则

- **外观主题（v1.2.0，Gemini 极简高级风格）**：
  - 顶部「外观主题」分段选择：`跟随系统` / `浅色` / `深色`，默认跟随系统；右侧实时显示「当前生效：浅色 / 深色（跟随系统自动检测）」。
  - 也可点击主窗口顶部栏右侧的太阳 / 月亮按钮一键切换；选择写入 `config.json` 的 `theme` 字段，下次启动自动沿用。
  - 切换后主窗口、提醒看板、强置顶弹窗、启动检查弹窗、托盘预览菜单、复选框勾选图标与系统原生控件（下拉箭头 / 日期弹窗）同步即时生效，无需重启。
- **启动与提醒**：
  - 开机自启开关（macOS 写入 `~/Library/LaunchAgents/com.casedeadline.reminder.plist`；Windows 写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`）。
  - 提示音开关与「试听提示音」。
- **数据与备份**：
  - 显示数据目录、数据库、日志、规则库路径；「打开数据目录」；
  - 「一键备份快照 (.zip)」生成 `backups/snapshot-YYYYMMDD-HHMMSS.zip`（内含 `data.db` + `rules.json` + 可选脱敏 `config.json`；默认不勾选配置，界面提示「备份文件不含 API Key，可安全迁移」）；
  - 「从备份恢复」支持新版 `.zip` 快照与旧版 `.db` 备份，恢复前自动校验并再次备份当前数据库作为回滚点；校验失败不会改动现有数据；快照中的配置恢复时不会覆盖本机 API Key。
- **大模型 API 增强（可选）**：
  - 启用开关、Base URL、API Key（默认隐藏，可勾选显示）、Model；
  - 「保存 API 配置」「测试连接」（最长等待 15 秒，成功/失败原因直接显示）；
  - 未填写完整时启用会被拦截；已启用但运行中失败会自动降级本地规则。
- **法定期限规则库**：
  - 列表展示规则名称、期限设置、默认提醒、属性（内置/自建/系统保留）；
  - 支持「新增规则」「编辑选中」「删除选中」「恢复默认规则」；
  - 「自定义日期」为系统保留项，不可修改或删除；
  - 修改或删除规则**不会改变**已加入看板的提醒截止日；编辑已有提醒时需按新规则重新选择（若原规则已删除，会保留原截止日并在保存时沿用原规则快照）。

---

## 五、内置法定期限规则

| # | 规则 | 推演方式 | 默认提醒 |
|---|------|----------|----------|
| 1 | 一审判决书送达 → 上诉期届满 | 基准日 + 15 天；涉外可选 +30 天 | 提前 7 / 3 / 1 天及当天 |
| 2 | 裁定书送达（可上诉类） → 上诉期届满 | 基准日 + 10 天；涉外可选 +30 天 | 提前 5 / 2 / 1 天及当天 |
| 3 | 银行存款冻结 → 续冻提醒 | 基准日 + 1 年 | 提前 30 / 15 / 7 / 3 天 |
| 4 | 动产查封/扣押 → 续封提醒 | 基准日 + 2 年 | 提前 30 / 15 / 7 天 |
| 5 | 不动产/其他财产权查封 → 续封提醒 | 基准日 + 3 年 | 提前 30 / 15 / 7 天 |
| 6 | 评估报告送达 → 评估异议期届满 | 基准日 + 5 天 | 提前 3 / 1 天及当天 |
| 7 | 开庭传票/执行通知/特定期限 → 直接使用抓取日期 | 直接使用基准日 | 提前 7 / 3 / 1 天及当天 |
| 8 | 自定义日期 | 不自动推演，由用户自选目标日与提醒时间 | 无默认，由用户勾选/添加 |

- 月末/闰年边界自动回退：如 2024-02-29 + 1 年 = 2025-02-28；2024-01-31 + 1 个月 = 2024-02-29。
- 规则可新增自定义期限（天 / 个月 / 年）、可选涉外宽展期、默认提醒天数（0–3650，逗号分隔）。
- **所有推演结果均标注“建议值，需人工确认”。**

---

## 六、大模型 API 配置说明

兼容 OpenAI Chat Completions 格式，例如：

| 配置项 | DeepSeek 示例 | 内网转发端点示例 |
|--------|---------------|------------------|
| Base URL | `https://api.deepseek.com/v1` | `http://your-gateway/v1` |
| API Key | `sk-...` | 端点要求的 Key |
| Model | `deepseek-chat` | 端点提供的模型名 |

- 请求地址：`Base URL + /chat/completions`（若 Base URL 已以 `/chat/completions` 结尾则直接使用）。
- 请求仅包含从文档中提取出的**纯文本**（最多 24000 字），不发送本地文件、案件库或配置信息。
- 要求模型只返回 JSON 数组，字段：`event_hint`、`date`、`evidence_snippet`、`suggested_rule_id`、`confidence`。
- 大模型结果与本地规则结果合并去重（按日期），并标记来源“大模型”/“本地规则”。
- 超时：15 秒；断网、401/403、404、429、5xx、非 JSON、字段不合法等全部自动降级本地规则，界面提示“已使用本地规则提取”，详细原因写入日志（不记录 API Key）。
- API Key 以明文保存在 `~/CaseDeadlineReminder/config.json`，仅存本机；如使用共享电脑请注意文件权限。

---

## 七、开机自启实现

### macOS（LaunchAgent）

写入 `~/Library/LaunchAgents/com.casedeadline.reminder.plist`，核心字段：

- `Label`: `com.casedeadline.reminder`
- `ProgramArguments`: 打包后为 `[可执行文件, "--minimized"]`；源码运行为 `[.venv/bin/python, main.py, "--minimized"]`
- `RunAtLoad`: `true`
- `KeepAlive`: `false`

写入后尝试 `launchctl bootout` / `launchctl bootstrap gui/$UID` 立即加载；若立即加载失败，配置仍会在下次登录时生效，日志中有记录。关闭开关时移除 plist 并 `bootout`。

### Windows（注册表）

写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，值名 `CaseDeadlineReminder`，数据为 `"可执行文件路径" --minimized`（源码运行为 `"python.exe" "main.py" --minimized`）。关闭开关时删除该值。

> 说明：开机自启命令带 `--minimized`，启动后不弹出主窗口，只在托盘/菜单栏运行；到期提醒弹窗不受影响。

---

## 八、打包指南

> PyInstaller 不能跨平台交叉打包：`.app` 必须在 macOS 上构建，`.exe` 必须在 Windows 上构建。两个脚本均使用 `onedir` 模式（启动更快、OCR 模型加载更稳定，也避免单文件解压被杀毒软件误报）。分发 Windows 版本时请复制整个 `dist\CaseDeadlineReminder` 文件夹。

### macOS：生成 `.app`

```bash
cd CaseDeadlineReminder
chmod +x build_mac.sh
bash build_mac.sh
open dist/CaseDeadlineReminder.app
```

- 产物：`dist/CaseDeadlineReminder.app`
- 脚本会复用或创建 `.venv`，安装 `requirements.txt`，执行 PyInstaller（`--windowed`、`--osx-bundle-identifier com.casedeadline.reminder`、`--icon assets/app.icns`、`--add-data assets:assets`、`--collect-all rapidocr_onnxruntime / onnxruntime / pymupdf`），写入版本号并尝试 ad-hoc 签名。
- 已附带安装镜像 `dist/CaseDeadlineReminder-1.5.dmg`（App + Applications 快捷方式，双击后拖入即可安装）。重新生成：
  ```bash
  rm -rf .tmp/dmg && mkdir -p .tmp/dmg && cp -R dist/CaseDeadlineReminder.app .tmp/dmg/ \
    && ln -s /Applications .tmp/dmg/Applications \
    && hdiutil create -volname "CaseDeadlineReminder" -srcfolder .tmp/dmg -ov -format UDZO \
       dist/CaseDeadlineReminder-1.5.dmg && rm -rf .tmp/dmg
  ```
- 首次打开若被 Gatekeeper 拦截：右键 App → 打开；正式对外分发需使用 Apple Developer ID 签名并公证（notarize）。
- 应用图标由 `scripts/generate_icons.py` 统一生成（`assets/app.icns` 作为 App 图标，`assets/` 通过 `--add-data` 打入包内供界面线性图标与托盘使用）；修改图标后重新运行该脚本即可。

### Windows：生成 `.exe` 与安装包

```bat
cd CaseDeadlineReminder
build_windows.bat
```

- 产物：
  - `dist\CaseDeadlineReminder-Setup-1.5.exe` —— Inno Setup 安装包（推荐分发；默认安装到 `%LOCALAPPDATA%\Programs\CaseDeadlineReminder`，无需管理员权限，可创建开始菜单/桌面快捷方式，卸载保留用户数据）
  - `dist\CaseDeadlineReminder\CaseDeadlineReminder.exe` —— 绿色免安装目录版（整个文件夹一起分发）
  - `dist\CaseDeadlineReminder-Portable-1.5.zip` —— 绿色版压缩包
- 需要已安装 Python 3.13（脚本优先用 `py -3.13`，找不到时自动回退 `py -3` / `python`，并创建独立的 `.venv`）；如需生成 Setup 安装包，还需安装 Inno Setup 6（`winget install --id JRSoftware.InnoSetup -e`，或从 https://jrsoftware.org/isdl.php 下载）。未检测到 Inno Setup 时脚本不会报错，仅生成绿色版并给出提示。
- 脚本会复用或创建 `.venv`，安装依赖并执行 PyInstaller（`--windowed`、`--icon assets\app.ico`、`--add-data "assets;assets"`、`--collect-all rapidocr_onnxruntime / onnxruntime / pymupdf`），随后调用 `ISCC.exe installer.iss` 生成安装包。
- 安装包与程序均未做商业代码签名，首次运行可能出现 SmartScreen 提示（更多信息 → 仍要运行）或杀毒软件误报；正式分发建议使用代码签名证书签名。
- Windows 版图文使用说明见 `docs/CaseDeadlineReminder-使用说明.pdf`，已随安装包一并分发；新版图文操作指南 `docs/案件期限提醒-操作指南.pdf` 也已打包进安装程序的 `docs` 目录。
- 对外分发的 Windows 套件：`output/CaseDeadlineReminder-Windows-Kit-v1.5.zip`，根目录附 `安装步骤-先看这里.txt`（给同事的 5 步生成/安装说明），已包含 v1.5 全部源码（含 `mailer.py`、`ui/email_log_dialog.py`）、`assets/` 图标与 13 页操作指南 PDF，解压即可按步骤生成 `Setup-1.5.exe` 安装包。

---

## 九、数据、备份与故障排查

| 项目 | 位置 |
|------|------|
| 数据目录 | `~/CaseDeadlineReminder/`（Windows：`%USERPROFILE%\CaseDeadlineReminder\`） |
| 数据库 | `~/CaseDeadlineReminder/data.db` |
| 规则库 | `~/CaseDeadlineReminder/rules.json` |
| 配置 | `~/CaseDeadlineReminder/config.json` |
| 日志 | `~/CaseDeadlineReminder/app.log`（滚动，最多约 8 MB） |
| 备份 | `~/CaseDeadlineReminder/backups/` |

- **升级/替换程序**：直接替换 `.app` 或 `dist\CaseDeadlineReminder` 文件夹即可，用户目录数据不受影响。
- **数据迁移到新电脑**：复制整个 `~/CaseDeadlineReminder/` 目录（至少 `data.db` 与 `rules.json`）；或使用内置备份/恢复。
- **单实例**：通过 `app.lock`（`QLockFile`，15 秒 stale 检测）防止多开；再次启动会通过本地套接字唤醒已有实例的主窗口（若已有实例正在后台运行）。
- **弹窗不显示？** 检查系统通知/专注模式、是否点击过「退出程序」；查看 `app.log`；在托盘菜单点击「立即检查提醒」。
- **扫描件识别慢或失败？** OCR 在后台线程执行，首次加载模型约 1–3 秒；低质量图片/倾斜扫描件识别率有限，请手动核对或使用「手动新建」。PDF 超过 300 页仅解析前 300 页，单份材料最多 OCR 60 个扫描页。
- **提示音无声？** macOS 检查系统音量与 `/System/Library/Sounds/Glass.aiff`；Windows 使用系统 `SystemExclamation` 声音；系统静音/勿扰模式下弹窗仍会显示。可在设置页点击「试听提示音」。
- **配置损坏？** `config.json` 读取失败会回退默认配置并写日志；`rules.json` 损坏会备份为 `rules.json.corrupt` 并恢复默认规则；`data.db` 损坏时请用备份恢复。
- **重置全部数据？** 退出程序后备份并删除 `~/CaseDeadlineReminder/` 目录，再次启动会自动重建空库与默认规则。

---

## 十、开发与测试

```bash
# 自检（无需 GUI）
.venv/bin/python self_check.py

# 离屏启动冒烟（无显示器环境）
QT_QPA_PLATFORM=offscreen CDR_DATA_DIR=/tmp/cdr-dev-data .venv/bin/python main.py
```

- 数据库结构版本通过 `PRAGMA user_version` 管理，当前为 v1；`db.init_db()` 可重复调用并自动补齐缺失列。
- 后台轮询在 Qt 主线程执行，SQLite 操作均为毫秒级；OCR/大模型调用在 daemon 后台线程执行，结果通过 Qt 信号切回主线程。
- 关闭主窗口仅隐藏；真正退出走托盘「退出程序」或系统退出信号，退出时停止定时器、强制关闭弹窗并释放单实例锁。

---

## 十一、更新日志

### v1.5（个人邮件提醒 + 邮件发送痕迹记录）

- **个人邮件提醒（可选）**：`mailer.py` 仅使用标准库 `smtplib` / `email.message`，新增 QQ 邮箱（`smtp.qq.com:465`，SSL/TLS）与 163 邮箱（`smtp.163.com:465`，SSL/TLS）两个简洁预设，默认自发自收；`EmailCenter` 后台守护线程异步发信（`timeout=15` 秒），先弹本地强置顶弹窗再发信，断网 / 超时 / 授权码错误绝不阻塞界面；按 `reminder_id + node_key` 去重；默认「仅发送摘要」脱敏；授权码仅存本机 `config.json`，备份 / 导出自动排除。
- **设置页邮件卡片与内置教程**：设置页新增「邮件提醒（可选）」卡片——总开关、QQ / 163 分段选择、通道提示、邮箱地址、SMTP 授权码（默认遮蔽 + 显示切换）、摘要开关、[保存邮件配置] / [发送测试邮件]、最近一次发送状态；卡片标题栏提供 **[使用教程]**（只读三部分：功能说明、如何开启 SMTP 授权并填写、断网或发送失败时的处理）。
- **邮件发送痕迹记录**：`db.py` 平滑迁移至 `SCHEMA_VERSION = 3`（新增 `email_logs` 表与 3 个索引，旧库自动升级且保留原数据）；成功 / 失败 / 跳过（未开启总开关、配置不完整、节点已发送过）各路径均留痕且脱敏，绝不写入授权码；设置页标题栏 **[发送记录]** 打开 `ui/email_log_dialog.py` 弹窗：统计胶囊、状态筛选、搜索、7 列记录表、失败记录 [重试发送]（后台线程并同步节点发送状态）、双击详情、[刷新] / [导出 CSV] / [清理旧记录]（30 天 / 90 天 / 全部，二次确认）。
- **操作指南与文档**：`docs/案件期限提醒-操作指南.html/pdf` 升级为 **13 页**——版本号 1.5、封面新增「邮件兜底」卡片、设置与规则页同步「不含 API Key 与 SMTP 授权码」文案，新增第 9–11 页「邮件提醒设置（含摘要邮件示例）」「使用教程弹窗」「邮件发送记录（含详情与状态说明）」，最后一页双主题补充邮件卡片与弹窗换肤说明；`docs/安装步骤-先看这里.txt` 同步为 v1.5 与 13 页指南。
- **自检**：`self_check.py` 扩充邮件提醒、邮件发送记录、邮件设置页与发送记录弹窗界面用例，共 **342 项全部通过**。

### v1.2.0（UI 视觉升级：浅色 / 深色双主题 + 新版极简图标）

- **Gemini 极简高级风格双主题**：`ui/theme.py` 以统一 `ThemeTokens` 管理两套语义色 Token，界面不再硬编码颜色——浅色（温润纸感）：`bg_canvas #F8FAFD`、`bg_surface #F0F4F9`、`bg_card #FFFFFF`、`bg_hover #E9EEF6`、`bg_pressed #DCE4F0`、`bg_selected #D3E3FD`、`border_subtle #E1E3E1`、`border_focus #0B57D0`、`text_primary #1F1F1F`、`text_secondary #444746`、`text_muted #747775`、`accent #0B57D0`、`accent_hover #0842A0`、`accent_text #FFFFFF`、`danger #B3261E/#F9DEDC`、`warning #8F5A00/#FEF7E0`、`success #146C2E/#E6F4EA`、`distractor #8E918F/#F3F5F8`；深色（温润深炭灰）：`bg_canvas #131314`、`bg_surface #1E1F20`、`bg_card #1E1F20`、`bg_hover #282A2C`、`bg_pressed #333537`、`bg_selected #004A77`、`border_subtle #2D2F31`、`border_focus #A8C7FA`、`text_primary #E3E3E3`、`text_secondary #C4C7C5`、`text_muted #8E918F`、`accent #A8C7FA`、`accent_hover #C2E7FF`、`accent_text #062E6F`、`danger #F2B8B5/#412423`、`warning #FDE293/#3A3118`、`success #A8DAB5/#1B3523`、`distractor #6E7072/#18191A`；`config.json` 新增 `theme`（`system` / `light` / `dark`，默认 `system`）。
- **系统级界面重绘**：顶部栏改为「品牌 + 右侧轻量统计胶囊（逾期 / 今日 / 待办）+ 太阳/月亮按钮」，下方为居中胶囊分段导航（选中 `bg_selected`，取消矩形下划线 Tab）；拖拽上传区 `bg_surface` + 细虚线 12px 圆角，悬停/拖入切 `border_focus`；左侧日期卡片带左侧 3px 语义色条，选中 `border_focus` 描边 + 极淡高亮底，低置信度通用「日期事项」自动弱化为 `distractor_bg/distractor_fg`（仍可点击/预览/删除）；右侧表单为扁平 `bg_surface` 8px 圆角输入框，截止日期升级为独立高光子卡片（大号等宽数字 + 琥珀「建议值，需人工确认」胶囊 + 一键顺延），提前提醒天数改为可点击胶囊 Chip，预计提醒时间预览为独立 `bg_surface` 容器且每条带状态小胶囊（即将触发 / 已过，将跳过 / 已过 09:00，保存后将立即提醒）；看板表格仅保留极淡横向分割线、行高 44px、整行悬停 `bg_hover`、紧急度圆角胶囊徽章；置顶弹窗改为 `bg_card` + 16px 圆角 + 顶部柔和语义色浅底横幅（逾期 `danger_bg` / 今日 `warning_bg`），主按钮实心强调色胶囊、其余柔和次级胶囊；日历弹窗隐藏周数列、年月栏 `bg_surface`、选中日期强调色圆形胶囊、今天细描边圆环、周末与非本月日期克制区分；滚动条 6px 透明轨道圆角胶囊；字体层级统一为 18–20px 标题 / 15–16px 区块标题 / 13px 正文 / 12px 辅助说明，日期与倒计时启用等宽数字。
- **主题切换入口与即时生效**：设置页顶部新增「外观主题」分段选择（跟随系统 / 浅色 / 深色 + 当前生效说明）；主窗口导航栏右侧新增太阳 / 月亮一键切换按钮（图标与 Tooltip 随主题变化）；切换后主窗口、提醒看板、强置顶弹窗、启动检查弹窗、托盘预览菜单同步换肤，无需重启；`跟随系统` 模式下监听系统外观变化自动切换。
- **新版应用图标与线性图标**：新增可重复运行的 `scripts/generate_icons.py`，绘制圆角日历外框 + 时钟符号（浅银白微渐变底座 + 司法蓝主体 + 琥珀提醒圆点），导出 `assets/app.png`（1024）、`assets/app.icns`、`assets/app.ico`；`assets/icons/` 新增 14 个 24×24 线性 SVG（上传、导入核对、看板、设置、删除、清空、搜索、日历、时钟、太阳、月亮、托盘单色模板、勾选等），界面导航 Tab、拖拽上传区、搜索框、删除 / 清空按钮与托盘模板全部改用新图标。
- **原生质感细节**：统一圆角（大卡片 10px、按钮 / 小标签 6–8px），去掉网页式重投影；macOS 使用 PingFang SC、Windows 使用 Microsoft YaHei UI；看板截止日期与「剩余」列启用等宽数字（tnum）；细长自定义滚动条悬停变深；小屏下表单与预览框不截断重叠。
- **置顶弹窗双主题**：浅色沿用高饱和状态底色（逾期 `#991B1B` / 今天 `#DC2626` / 即将到期 `#EA580C` / 更晚 `#1D4ED8`），主按钮改为白底 + 状态色文字；深色使用深底 + 亮色文字 + 亮色主按钮（逾期 `#3B181A` / 今天与即将到期 `#33270F` / 更晚 `#1E293B`），高对比且不刺眼。
- **修复与优化**：修复 macOS 程序坞（Dock）图标发糊——macOS 不再在运行时用 QIcon 覆盖应用图标，直接沿用包内 `app.icns` 的 1024px 高清代表（Windows 等平台仍设置窗口图标）；主窗口标题栏图标按屏幕缩放倍率取图保持锐利；深色主题下复选框勾选图标改为独立白色勾选 SVG（此前深色下勾选框为空白）；设置页数据路径在主目录下自动缩写为 `~/...`；同步适配 `QPalette` 让下拉箭头、日期弹窗等原生控件随主题切换。
- **打包与文档**：`build_mac.sh` / `build_windows.bat` 增加 `--icon` 与 `--add-data assets`，保证新图标与 SVG 资源进包；版本号统一升至 1.2.0；更新 `dist/CaseDeadlineReminder.app`（`CFBundleShortVersionString=1.2.0`，包内 `Resources/assets/` 含图标与 23 个 SVG）与 `dist/CaseDeadlineReminder-1.2.0.dmg`；操作指南升级为 10 页（全新浅色界面截图与标注、版本号 1.2.0、新增第 10 页「浅色 / 深色双主题」）。
- **自检**：`self_check.py` 扩展至 254 项，新增浅/深 ThemeTokens 必需键与色值合法性校验、双主题 QSS 覆盖校验（主窗口 / 胶囊 Tab / 卡片 / 输入框 / 表格 / QCalendarWidget / 滚动条）、点击展开日历与滚轮拦截、快捷时刻、原文预览、日期卡片语义色条与干扰日期弱化、截止日期高光卡片与预览状态胶囊、主题配置读写与非法值回退、图标文件存在与可加载、深浅主题渲染差异、设置页分段控件 / 导航栏按钮切换、已打开弹窗与托盘菜单即时换肤、等宽数字字体、macOS 不运行时覆盖 Dock 图标等检查。

### v1.1.0（体验升级与结构重构）

- **预览框过期文案精确化**：区分「（已过，将跳过）」「（已过 09:00，保存后将立即提醒）」「（截止日已过，保存后将立即提醒）」，与保存后的真实调度策略完全一致；看板「下次提醒」无后续节点时统一显示 `—`（Tooltip「无后续提醒」）；小屏 / 高分屏下「自定义提醒 → 添加」按钮与预览框不再被截断或重叠。
- **法定节假日与顺延提示**：新增 2025–2027 年法定节假日 / 调休辅助模块；截止日落在周末或法定休假日时给出顺延建议与「一键顺延」按钮，由人工确认后生效，不自动改写。
- **多条提醒排队弹窗**：多条到期提醒进入同一置顶弹窗队列，顶部显示「待处理提醒 1 / N」，可左右切换、逐条处理，保留全部四个处理按钮与防误关机制。
- **完整快照备份**：备份升级为 `.zip` 快照（`data.db` + `rules.json` + 可选脱敏 `config.json`，默认不含明文 API Key），恢复兼容旧 `.db` 并自动创建回滚备份。
- **主窗口模块化拆分**：`ui/main_window.py` 按职责拆分为 `ui/import_tab.py`（Tab 1 导入核对）、`ui/board_tab.py`（Tab 2 提醒看板）、`ui/settings_tab.py`（Tab 3 设置与规则）与 `ui/common.py`（公共常量 / 样式 / 工具），功能、信号槽与样式保持不变，`ui/main_window.py` 继续导出原有顶层名称以兼容既有引用。
- **修复**：从左侧日期卡片新建提醒时，截止日严格按基准日与规则重新推演，不再把基准日误当「人工顺延」结果覆盖截止日；仅编辑已保存提醒时才保留人工顺延后的截止日。
- **操作指南同步更新**：`docs/案件期限提醒-操作指南.pdf` / `.html` 同步升级为 v1.1.0（共 9 页）：替换导入核对、预览、看板、排队弹窗、设置与规则等界面截图，更新预览精确文案、排队弹窗、快照备份说明，并新增「节假日顺延」图解页。
- **自检**：`self_check.py` 扩展至 203 项，新增节假日顺延、快照备份恢复、排队弹窗、小屏布局、拆分组合与日期卡片新建推演检查。

---

## 十二、免责声明

本软件仅提供期限计算与提醒的技术辅助，内置规则、大模型输出及自动推演结果均为**建议值，需人工确认**，可能存在识别错误、规则不适用或遗漏。使用者应自行核对原始材料与现行法律法规，并对是否采取法律行动及期限后果独立负责。
