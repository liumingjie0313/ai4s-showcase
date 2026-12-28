# 案件梳理工作平台

把 PDF、Word、图片、聊天记录等材料安全复制到案件目录，完成增量清洗、时间线抽取、病灶侦查，并生成可离线打开的单文件 HTML 工作台。

## 公开范围

本目录保留 Skill、`run.py`、`src/`、规则、通用模板和操作文档。未上传任何真实案件目录、`cases/` 运行数据、日志、OCR/LLM 凭据或 `.venv`。

## 最小运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py --help
```

处理私有材料时，建议先建立一个独立测试案件：

```bash
.venv/bin/python run.py --auto \
  --case "本地测试案件" \
  --source "/绝对路径/已脱敏测试材料"
```

平台只复制输入，不移动、删除或改名源文件。配置了云端 OCR 或大模型时，材料可能发送到相应服务；纯本地处理需显式选择本地 OCR 且不配置 LLM Key。
