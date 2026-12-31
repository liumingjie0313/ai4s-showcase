# 态度极化仿真最小实现（路线 A + B）

- 设计文档：`DESIGN.md`；运行工件：`runs/run.json`
- 路线 A（Mesa 规则世界 + 指标 + A/B 留痕）：
  ```bash
  ../../../.venv/bin/python src/sim.py
  ```
- 路线 B（Streamlit 配置台：侧栏改参数 → 运行 → 曲线/网络回放/逐轮留痕）：
  ```bash
  ../../../.venv/bin/streamlit run app.py
  ```
- 零 LLM 调用、零 API key；同 seed 输出完全一致。
