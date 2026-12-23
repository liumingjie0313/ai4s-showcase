// dsh-segregation —— 迷你社会仿真工具插件：谢林隔离模型 · 迷你动态模拟器

export const name = 'segregation-plugin'

// cordis 服务注入：apply 里要用 ctx.tools（与 dsh-cite 同款）
export const inject = ['tools']

// ===== 带种子的伪随机数（mulberry32）：同 seed → 演化轨迹完全一致，结果可复现 =====
function mulberry32(seed) {
  let a = seed >>> 0
  return function () {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function validateGrid(grid) {
  if (!Array.isArray(grid) || grid.length === 0) throw new Error('grid 必须是非空二维数组')
  const rows = grid.length
  const cols = grid[0].length
  if (rows > 40 || cols > 40) throw new Error('网格最大 40×40')
  for (const row of grid) {
    if (!Array.isArray(row) || row.length !== cols) throw new Error('grid 各行长度必须一致')
    for (const cell of row) {
      if (cell !== 'A' && cell !== 'B' && cell !== '.') throw new Error(`格子只能取 "A"、"B"、"."，发现：${cell}`)
    }
  }
  return { rows, cols }
}

// von Neumann 四邻域同类比例；返回 null 表示孤立（无同类异类邻居）
function sameRatioAt(grid, r, c, rows, cols) {
  const cell = grid[r][c]
  let same = 0
  let total = 0
  for (const [dr, dc] of [[-1, 0], [1, 0], [0, 1], [0, -1]]) {
    const nr = r + dr
    const nc = c + dc
    if (nr < 0 || nr >= rows || nc < 0 || nc >= cols) continue
    const nb = grid[nr][nc]
    if (nb === '.') continue
    total++
    if (nb === cell) same++
  }
  return total === 0 ? null : same / total
}

// ===== 单帧指标：谢林规则的"体检报告"，纯函数、可独立单测 =====
// grid：二维数组，每格取 "A" / "B" / "."（空）；tolerance：容忍阈值 0–1
export function segregationIndex(grid, tolerance = 0.3) {
  const { rows, cols } = validateGrid(grid)
  let occupied = 0
  let isolated = 0
  let happy = 0
  let ratioSum = 0
  let ratioCount = 0
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const cell = grid[r][c]
      if (cell === '.') continue
      occupied++
      const ratio = sameRatioAt(grid, r, c, rows, cols)
      if (ratio === null) {
        isolated++
        happy++ // 孤立无邻居：没有搬迁理由，计为满意
        continue
      }
      ratioSum += ratio
      ratioCount++
      if (ratio >= tolerance) happy++
    }
  }
  return {
    rows,
    cols,
    occupied,
    isolated,
    happy,
    unhappy: occupied - happy,
    avgRatio: ratioCount > 0 ? ratioSum / ratioCount : null,
  }
}

// ===== 单步演化：不满意者按种子随机序，逐个搬到"搬后会满意"的随机空格 =====
export function step(grid, tolerance, rng) {
  const { rows, cols } = validateGrid(grid)
  const g = grid.map((row) => row.slice())
  const unhappy = []
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (g[r][c] === '.') continue
      const ratio = sameRatioAt(g, r, c, rows, cols)
      if (ratio !== null && ratio < tolerance) unhappy.push([r, c])
    }
  }
  for (let i = unhappy.length - 1; i > 0; i--) {
    // Fisher–Yates 洗牌（种子随机）：决定本步内谁先搬
    const j = Math.floor(rng() * (i + 1))
    ;[unhappy[i], unhappy[j]] = [unhappy[j], unhappy[i]]
  }
  let moved = 0
  for (const [r, c] of unhappy) {
    const agent = g[r][c]
    const candidates = []
    for (let rr = 0; rr < rows; rr++) {
      for (let cc = 0; cc < cols; cc++) {
        if (g[rr][cc] !== '.') continue
        g[rr][cc] = agent // 试探性放入
        const ratio = sameRatioAt(g, rr, cc, rows, cols)
        g[rr][cc] = '.' // 撤回
        if (ratio !== null && ratio >= tolerance) candidates.push([rr, cc])
      }
    }
    if (candidates.length === 0) continue // 无处可去：原地留下
    const [nr, nc] = candidates[Math.floor(rng() * candidates.length)]
    g[r][c] = '.'
    g[nr][nc] = agent
    moved++
  }
  return { grid: g, moved, stats: segregationIndex(g, tolerance) }
}

// ===== 主循环：跑到无人不满意（收敛）或 maxSteps 截断 =====
export function runSchelling(grid, tolerance = 0.3, { maxSteps = 100, seed = 42 } = {}) {
  validateGrid(grid)
  if (typeof tolerance !== 'number' || Number.isNaN(tolerance) || tolerance < 0 || tolerance > 1) {
    throw new Error('tolerance 必须是 0–1 之间的数字')
  }
  if (!Number.isInteger(maxSteps) || maxSteps < 1 || maxSteps > 500) {
    throw new Error('maxSteps 必须是 1–500 的整数')
  }
  if (!Number.isInteger(seed)) throw new Error('seed 必须是整数')
  const rng = mulberry32(seed)
  let g = grid.map((row) => row.slice())
  const trace = [{ step: 0, unhappy: segregationIndex(g, tolerance).unhappy }]
  let steps = 0
  let converged = trace[0].unhappy === 0
  while (!converged && steps < maxSteps) {
    const res = step(g, tolerance, rng)
    g = res.grid
    steps++
    converged = res.stats.unhappy === 0
    trace.push({ step: steps, unhappy: res.stats.unhappy, moved: res.moved })
  }
  return {
    initialGrid: grid.map((row) => row.slice()),
    finalGrid: g,
    converged,
    steps,
    trace,
    finalStats: segregationIndex(g, tolerance),
    tolerance,
    seed,
  }
}

// ===== 插件本体：启动时给模型注册 run_schelling 工具 =====
export function apply(ctx) {
  console.log('[segregation] plugin loaded!') // 你的代码在 dsh 启动时执行的直接证据
  ctx.tools.register({
    name: 'run_schelling',
    description:
      '谢林隔离模型迷你动态模拟器：给定居住网格（"A"/"B"/"."），同类邻居比例低于容忍阈值的不满意 agent 会逐步搬迁到"搬后会满意"的空格，直到全员满意或达到 maxSteps；返回初始/终局网格、逐步轨迹与解读。用于社会仿真教学：观察居住隔离如何涌现。',
    parameters: {
      type: 'object',
      properties: {
        grid: {
          type: 'array',
          description:
            '初始网格：数组的数组，每格为 "A"、"B" 或 "."（空），最大 40×40。例：[["A","B"],["B","A"]]',
          items: { type: 'array', items: { type: 'string', enum: ['A', 'B', '.'] } },
        },
        tolerance: {
          type: 'number',
          description: '谢林容忍阈值（0–1）：同类邻居比例达到该值即"满意"。默认 0.3',
        },
        maxSteps: {
          type: 'number',
          description: '最大演化步数（1–500）。默认 100',
        },
        seed: {
          type: 'number',
          description: '随机种子（整数）：同种子演化轨迹完全一致。默认 42',
        },
      },
      required: ['grid'],
    },
    output: {
      // schema 只要求是对象即可（最简写法，同 dsh-cite 的 cite_health）；渲染交给 render
      schema: { type: 'object', additionalProperties: true },
      render: (_args, value) => {
        const v = value ?? {}
        const fmt = (grid) => (grid ?? []).map((row) => row.join('')).join('\n')
        const f = v.finalStats ?? {}
        const pct =
          f.avgRatio === null || f.avgRatio === undefined
            ? '无（所有 agent 都孤立）'
            : (f.avgRatio * 100).toFixed(1) + '%'
        const tr = v.trace ?? []
        const shown = tr.length > 12 ? [...tr.slice(0, 8), null, ...tr.slice(-3)] : tr
        const traceText = shown.map((t) => (t === null ? '…' : `${t.step}:${t.unhappy}`)).join(' → ')
        const lines = [
          `容忍阈值 ${v.tolerance}，随机种子 ${v.seed}：演化 ${v.steps} 步，${
            v.converged ? '已收敛（全员满意）' : '达到 maxSteps 仍未收敛'
          }`,
          '',
          '初始网格：',
          fmt(v.initialGrid),
          '',
          '终局网格：',
          fmt(v.finalGrid),
          '',
          `终局：平均同类邻居比例 ${pct}；满意 ${f.happy}，不满意 ${f.unhappy}（孤立 ${f.isolated}）`,
          `轨迹（步数:不满意数）：${traceText}`,
          v.verdict,
        ]
        return [{ type: 'text', text: lines.join('\n') }]
      },
    },
    async execute(rawArgs) {
      const args = rawArgs ?? {}
      const result = runSchelling(args.grid, args.tolerance ?? 0.3, {
        maxSteps: args.maxSteps ?? 100,
        seed: args.seed ?? 42,
      })
      return {
        ...result,
        verdict: result.converged
          ? '解读：演化已收敛——没有 agent 还想搬家。注意：即使阈值很温和，居住隔离也会自己涌现出来，这正是谢林模型的核心结论。'
          : '解读：maxSteps 内没找到"全员满意"的布局——可加大 maxSteps 或调低 tolerance 再试。',
      }
    },
  })
}
