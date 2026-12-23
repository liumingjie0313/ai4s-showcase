// dsh-schelling-ui —— 浏览器侧 bundle（完整工作台）。
// 挂载契约保持不变：window.__ModuleLoader__.load({ id, factory })，
// factory(require) 中 require('react') 由运行时注入，不打包；返回 { inject, apply }。
// 浏览器 CORE 与 dsh-segregation/index.js 同源：mulberry32、四邻域同类比例、
// Fisher–Yates 洗牌顺序、逐个搬迁规则。工作台支持更大网格，因此 validateGrid 不设 40×40 上限。
(function () {
  window.__ModuleLoader__.load({
    id: 'dsh-schelling-ui',
    factory: function (require) {
      const React = require('react')
      const h = React.createElement
      const { useState, useEffect, useRef, useCallback } = React

      // ===== CORE：谢林隔离模型（与 host 工具同源） =====
      const MAX_SIZE = 120

      function mulberry32(seed) {
        let a = seed >>> 0
        const rng = function () {
          a = (a + 0x6d2b79f5) >>> 0
          let t = a
          t = Math.imul(t ^ (t >>> 15), t | 1)
          t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
          return ((t ^ (t >>> 14)) >>> 0) / 4294967296
        }
        rng.snapshot = function () { return a }
        rng.restore = function (value) { a = value >>> 0 }
        return rng
      }

      function validateGrid(grid) {
        if (!Array.isArray(grid) || grid.length === 0) throw new Error('grid 必须是非空二维数组')
        const rows = grid.length
        if (!Array.isArray(grid[0]) || grid[0].length === 0) throw new Error('grid 必须是二维数组')
        const cols = grid[0].length
        if (rows > MAX_SIZE || cols > MAX_SIZE) throw new Error('网格最大 ' + MAX_SIZE + '×' + MAX_SIZE)
        for (let r = 0; r < rows; r++) {
          const row = grid[r]
          if (!Array.isArray(row)) throw new Error('grid 第 ' + (r + 1) + ' 行必须是数组')
          if (row.length !== cols) {
            throw new Error('grid 第 ' + (r + 1) + ' 行长度应为 ' + cols + '，实际为 ' + row.length)
          }
          for (let c = 0; c < cols; c++) {
            const cell = row[c]
            if (cell !== 'A' && cell !== 'B' && cell !== '.') {
              throw new Error('格子只能取 "A"、"B"、"."，发现第 ' + (r + 1) + ' 行第 ' + (c + 1) + ' 列：' + cell)
            }
          }
        }
        return { rows: rows, cols: cols }
      }

      function sameRatioAt(grid, r, c, rows, cols) {
        const cell = grid[r][c]
        let same = 0
        let total = 0
        if (r > 0) {
          const nb = grid[r - 1][c]
          if (nb !== '.') {
            total++
            if (nb === cell) same++
          }
        }
        if (r + 1 < rows) {
          const nb = grid[r + 1][c]
          if (nb !== '.') {
            total++
            if (nb === cell) same++
          }
        }
        if (c + 1 < cols) {
          const nb = grid[r][c + 1]
          if (nb !== '.') {
            total++
            if (nb === cell) same++
          }
        }
        if (c > 0) {
          const nb = grid[r][c - 1]
          if (nb !== '.') {
            total++
            if (nb === cell) same++
          }
        }
        return total === 0 ? null : same / total
      }

      function segregationIndex(grid, tolerance) {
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
              happy++
              continue
            }
            ratioSum += ratio
            ratioCount++
            if (ratio >= tolerance) happy++
          }
        }
        return {
          rows: rows,
          cols: cols,
          occupied: occupied,
          isolated: isolated,
          happy: happy,
          unhappy: occupied - happy,
          avgRatio: ratioCount > 0 ? ratioSum / ratioCount : null,
        }
      }

      function findEmptiesAndUnhappy(g, rows, cols, tolerance) {
        const unhappy = []
        const empties = []
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            const cell = g[r][c]
            if (cell === '.') {
              empties.push([r, c])
              continue
            }
            const ratio = sameRatioAt(g, r, c, rows, cols)
            if (ratio !== null && ratio < tolerance) unhappy.push([r, c])
          }
        }
        return { unhappy: unhappy, empties: empties }
      }

      function shuffleUnhappy(unhappy, rng) {
        for (let i = unhappy.length - 1; i > 0; i--) {
          const j = Math.floor(rng() * (i + 1))
          ;[unhappy[i], unhappy[j]] = [unhappy[j], unhappy[i]]
        }
      }

      function insertPosition(empties, r, c, cols) {
        const key = r * cols + c
        let lo = 0
        let hi = empties.length
        while (lo < hi) {
          const mid = (lo + hi) >> 1
          if (empties[mid][0] * cols + empties[mid][1] < key) lo = mid + 1
          else hi = mid
        }
        empties.splice(lo, 0, [r, c])
      }

      function anyMovable(g, tolerance, unhappy, empties, rows, cols) {
        for (const [r, c] of unhappy) {
          const agent = g[r][c]
          for (let i = 0; i < empties.length; i++) {
            const rr = empties[i][0]
            const cc = empties[i][1]
            g[rr][cc] = agent
            const ratio = sameRatioAt(g, rr, cc, rows, cols)
            g[rr][cc] = '.'
            if (ratio !== null && ratio >= tolerance) return true
          }
        }
        return false
      }

      // 一步 = 所有当前不满意者各搬迁一次（与 host 工具同口径）。
      function step(grid, tolerance, rng) {
        const { rows, cols } = validateGrid(grid)
        const g = grid.map((row) => row.slice())
        const init = findEmptiesAndUnhappy(g, rows, cols, tolerance)
        const unhappy = init.unhappy
        const empties = init.empties
        shuffleUnhappy(unhappy, rng)
        let moved = 0
        for (const [r, c] of unhappy) {
          const agent = g[r][c]
          const candidates = []
          for (let i = 0; i < empties.length; i++) {
            const rr = empties[i][0]
            const cc = empties[i][1]
            g[rr][cc] = agent
            const ratio = sameRatioAt(g, rr, cc, rows, cols)
            g[rr][cc] = '.'
            if (ratio !== null && ratio >= tolerance) candidates.push(i)
          }
          if (candidates.length === 0) continue
          const pick = candidates[Math.floor(rng() * candidates.length)]
          const nr = empties[pick][0]
          const nc = empties[pick][1]
          g[r][c] = '.'
          g[nr][nc] = agent
          moved++
          empties.splice(pick, 1)
          insertPosition(empties, r, c, cols)
        }
        return { grid: g, moved: moved, stats: segregationIndex(g, tolerance) }
      }

      // 一步 = 随机选一个当前不满意者，最多搬迁一次（步数更多，适合细步观察）。
      function stepSingle(grid, tolerance, rng) {
        const { rows, cols } = validateGrid(grid)
        const g = grid.map((row) => row.slice())
        const init = findEmptiesAndUnhappy(g, rows, cols, tolerance)
        const unhappy = init.unhappy
        const empties = init.empties
        if (unhappy.length === 0) {
          return { grid: g, moved: 0, stats: segregationIndex(g, tolerance), stalled: false }
        }
        const chosen = unhappy[Math.floor(rng() * unhappy.length)]
        const r = chosen[0]
        const c = chosen[1]
        const agent = g[r][c]
        const candidates = []
        for (let i = 0; i < empties.length; i++) {
          const rr = empties[i][0]
          const cc = empties[i][1]
          g[rr][cc] = agent
          const ratio = sameRatioAt(g, rr, cc, rows, cols)
          g[rr][cc] = '.'
          if (ratio !== null && ratio >= tolerance) candidates.push(i)
        }
        if (candidates.length === 0) {
          return {
            grid: g,
            moved: 0,
            stats: segregationIndex(g, tolerance),
            stalled: !anyMovable(g, tolerance, unhappy, empties, rows, cols),
          }
        }
        const pick = candidates[Math.floor(rng() * candidates.length)]
        const nr = empties[pick][0]
        const nc = empties[pick][1]
        g[r][c] = '.'
        g[nr][nc] = agent
        return { grid: g, moved: 1, stats: segregationIndex(g, tolerance), stalled: false }
      }

      function nowMs() {
        return typeof performance !== 'undefined' && performance && typeof performance.now === 'function'
          ? performance.now()
          : Date.now()
      }

      function yieldToMain() {
        return new Promise(function (resolve) { setTimeout(resolve, 0) })
      }

      // 与 step() 同一套规则与随机消耗顺序，但每 12ms 让出主线程一次，
      // 避免大网格把页面同步卡住；取消时不提交当前步的局部结果。
      async function stepAsync(grid, tolerance, rng, isCancelled) {
        const { rows, cols } = validateGrid(grid)
        const g = grid.map((row) => row.slice())
        const init = findEmptiesAndUnhappy(g, rows, cols, tolerance)
        const unhappy = init.unhappy
        const empties = init.empties
        shuffleUnhappy(unhappy, rng)
        let moved = 0
        let sliceStart = nowMs()
        for (const [r, c] of unhappy) {
          if (isCancelled && isCancelled()) return { cancelled: true }
          if (nowMs() - sliceStart > 12) {
            await yieldToMain()
            if (isCancelled && isCancelled()) return { cancelled: true }
            sliceStart = nowMs()
          }
          const agent = g[r][c]
          const candidates = []
          for (let i = 0; i < empties.length; i++) {
            const rr = empties[i][0]
            const cc = empties[i][1]
            g[rr][cc] = agent
            const ratio = sameRatioAt(g, rr, cc, rows, cols)
            g[rr][cc] = '.'
            if (ratio !== null && ratio >= tolerance) candidates.push(i)
          }
          if (candidates.length === 0) continue
          const pick = candidates[Math.floor(rng() * candidates.length)]
          const nr = empties[pick][0]
          const nc = empties[pick][1]
          g[r][c] = '.'
          g[nr][nc] = agent
          moved++
          empties.splice(pick, 1)
          insertPosition(empties, r, c, cols)
        }
        return { cancelled: false, grid: g, moved: moved, stats: segregationIndex(g, tolerance) }
      }

      function runSchelling(grid, tolerance, options) {
        const opts = options || {}
        const tol = tolerance === undefined ? 0.3 : tolerance
        const maxSteps = opts.maxSteps === undefined ? 100 : opts.maxSteps
        const seed = opts.seed === undefined ? 42 : opts.seed
        validateGrid(grid)
        if (typeof tol !== 'number' || Number.isNaN(tol) || tol < 0 || tol > 1) {
          throw new Error('tolerance 必须是 0–1 之间的数字')
        }
        if (!Number.isInteger(maxSteps) || maxSteps < 1 || maxSteps > 500) {
          throw new Error('maxSteps 必须是 1–500 的整数')
        }
        if (!Number.isInteger(seed)) throw new Error('seed 必须是整数')
        const rng = mulberry32(seed)
        let g = grid.map((row) => row.slice())
        const trace = [{ step: 0, unhappy: segregationIndex(g, tol).unhappy }]
        let steps = 0
        let converged = trace[0].unhappy === 0
        while (!converged && steps < maxSteps) {
          const res = step(g, tol, rng)
          g = res.grid
          steps++
          converged = res.stats.unhappy === 0
          trace.push({ step: steps, unhappy: res.stats.unhappy, moved: res.moved })
        }
        return {
          initialGrid: grid.map((row) => row.slice()),
          finalGrid: g,
          converged: converged,
          steps: steps,
          trace: trace,
          finalStats: segregationIndex(g, tol),
          tolerance: tol,
          seed: seed,
        }
      }

      function randomGrid(size, density, seed) {
        const rng = mulberry32(seed)
        const grid = []
        for (let r = 0; r < size; r++) {
          const row = []
          for (let c = 0; c < size; c++) {
            if (rng() < density) row.push(rng() < 0.5 ? 'A' : 'B')
            else row.push('.')
          }
          grid.push(row)
        }
        return grid
      }

      function createSim(grid, tolerance, seed) {
        const stats = segregationIndex(grid, tolerance)
        return {
          grid: grid,
          stats: stats,
          step: 0,
          totalMoves: 0,
          converged: stats.unhappy === 0,
          stalled: stats.unhappy > 0 && stats.occupied === stats.rows * stats.cols,
          rng: mulberry32(seed),
        }
      }

      // ===== 参数与控制 =====
      const DEFAULT_PARAMS = {
        size: 50,
        tolerance: 0.3,
        density: 0.8,
        stepsPerFrame: 1,
        delay: 60,
        seed: 42,
        moveMode: 'single',
      }
      const SIZE_PRESETS = [20, 50, 100]
      const COLORS = { A: '#2563eb', B: '#ea580c' }

      const CSS = [
        '.shw-root{box-sizing:border-box;height:100%;min-height:540px;overflow:auto;padding:calc(24px + var(--dsh-frame-top-clearance,0px)) 24px 24px max(24px,var(--dsh-frame-leading-clearance,0px));background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary);font-family:inherit;}',
        '.shw-header{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;padding-bottom:18px;}',
        '.shw-title{margin:0;font-size:20px;line-height:1.3;font-weight:650;letter-spacing:-0.01em;}',
        '.shw-subtitle{margin:6px 0 0;font-size:13px;line-height:1.6;color:var(--dsw-alias-label-secondary);}',
        '.shw-status{display:inline-flex;align-items:center;flex-shrink:0;border:1px solid var(--dsw-alias-border-l1);background:var(--dsw-alias-bg-layer-1);color:var(--dsw-alias-label-secondary);border-radius:999px;padding:4px 10px;font-size:12px;line-height:1.4;}',
        '.shw-status.is-running{border-color:var(--dsw-alias-brand-primary);color:var(--dsw-alias-brand-primary);}',
        '.shw-status.is-success{border-color:var(--dsw-alias-state-success-primary);color:var(--dsw-alias-state-success-primary);}',
        '.shw-status.is-error{border-color:var(--dsw-alias-state-error-primary);color:var(--dsw-alias-state-error-primary);}',
        '.shw-layout{display:grid;grid-template-columns:minmax(250px,300px) minmax(0,1fr);gap:20px;align-items:start;}',
        '@media (max-width:860px){.shw-layout{grid-template-columns:minmax(0,1fr);}}',
        '.shw-card{box-sizing:border-box;background:var(--dsw-alias-bg-layer-1);border:1px solid var(--dsw-alias-border-l1);border-radius:12px;padding:16px;}',
        '.shw-controls{display:flex;flex-direction:column;gap:14px;}',
        '.shw-field{display:flex;flex-direction:column;gap:6px;min-width:0;}',
        '.shw-field-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;font-size:13px;font-weight:550;}',
        '.shw-field-value{font-size:12px;font-weight:500;color:var(--dsw-alias-label-secondary);font-variant-numeric:tabular-nums;}',
        '.shw-help{margin:0;font-size:11px;line-height:1.5;color:var(--dsw-alias-label-secondary);}',
        '.shw-seg{display:flex;align-items:center;flex-wrap:wrap;gap:6px;}',
        '.shw-seg-btn{appearance:none;border:1px solid var(--dsw-alias-border-l1);background:var(--dsw-alias-bg-layer-2);color:var(--dsw-alias-label-primary);border-radius:6px;padding:5px 8px;font:inherit;font-size:12px;line-height:1.3;cursor:pointer;}',
        '.shw-seg-btn:hover{border-color:var(--dsw-alias-border-l2);}',
        '.shw-seg-btn.is-active{border-color:var(--dsw-alias-brand-primary);color:var(--dsw-alias-brand-primary);}',
        '.shw-size-input{width:64px;box-sizing:border-box;background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary);border:1px solid var(--dsw-alias-border-l1);border-radius:6px;padding:5px 6px;font:inherit;font-size:12px;line-height:1.3;}',
        '.shw-input{width:100%;box-sizing:border-box;background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary);border:1px solid var(--dsw-alias-border-l1);border-radius:6px;padding:6px 8px;font:inherit;font-size:13px;line-height:1.4;}',
        '.shw-input:focus,.shw-size-input:focus,.shw-seg-btn:focus-visible,.shw-btn:focus-visible,.shw-textarea:focus{outline:2px solid var(--dsw-alias-brand-primary);outline-offset:1px;}',
        'input[type=range].shw-range{width:100%;accent-color:var(--dsw-alias-brand-primary);}',
        '.shw-actions{display:flex;gap:8px;flex-wrap:wrap;padding-top:2px;}',
        '.shw-btn{appearance:none;border:1px solid var(--dsw-alias-border-l1);background:var(--dsw-alias-bg-layer-2);color:var(--dsw-alias-label-primary);border-radius:8px;padding:8px 12px;font:inherit;font-size:13px;line-height:1.3;cursor:pointer;}',
        '.shw-btn:hover{border-color:var(--dsw-alias-border-l2);}',
        '.shw-btn-primary{border-color:var(--dsw-alias-brand-primary);background:var(--dsw-alias-bg-layer-1);color:var(--dsw-alias-brand-primary);font-weight:650;}',
        '.shw-btn:disabled{opacity:0.55;cursor:default;}',
        '.shw-hint{margin:0;font-size:12px;line-height:1.5;color:var(--dsw-alias-state-warn-primary);}',
        '.shw-import{border-top:1px solid var(--dsw-alias-border-l1);padding-top:10px;display:flex;flex-direction:column;gap:8px;font-size:13px;}',
        '.shw-import>summary{cursor:pointer;color:var(--dsw-alias-label-secondary);font-size:12px;user-select:none;}',
        '.shw-textarea{width:100%;box-sizing:border-box;resize:vertical;background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary);border:1px solid var(--dsw-alias-border-l1);border-radius:6px;padding:6px 8px;font:12px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;}',
        '.shw-error{margin:0;font-size:12px;line-height:1.5;color:var(--dsw-alias-state-error-primary);}',
        '.shw-stage{display:flex;flex-direction:column;gap:14px;min-width:0;}',
        '.shw-stage-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;}',
        '.shw-legend{display:flex;align-items:center;gap:14px;font-size:12px;color:var(--dsw-alias-label-secondary);}',
        '.shw-legend>span{display:inline-flex;align-items:center;gap:5px;}',
        '.shw-dot{display:inline-block;width:10px;height:10px;border-radius:2px;}',
        '.shw-dot-a{background:#2563eb;}.shw-dot-b{background:#ea580c;}.shw-dot-empty{background:var(--dsw-alias-bg-layer-2);border:1px solid var(--dsw-alias-border-l2);}',
        '.shw-grid-meta{font-size:12px;color:var(--dsw-alias-label-secondary);font-variant-numeric:tabular-nums;}',
        '.shw-canvas-wrap{border:1px solid var(--dsw-alias-border-l1);border-radius:8px;overflow:hidden;background:var(--dsw-alias-bg-layer-2);}',
        '.shw-canvas{display:block;width:100%;height:auto;background:var(--dsw-alias-bg-layer-2);}',
        '.shw-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;}',
        '@media (max-width:560px){.shw-stats{grid-template-columns:repeat(2,minmax(0,1fr));}}',
        '.shw-stat{display:flex;flex-direction:column;gap:4px;box-sizing:border-box;background:var(--dsw-alias-bg-layer-2);border-radius:8px;padding:10px 12px;min-width:0;}',
        '.shw-stat-label{font-size:12px;line-height:1.4;color:var(--dsw-alias-label-secondary);}',
        '.shw-stat-value{font-size:20px;line-height:1.2;font-weight:650;font-variant-numeric:tabular-nums;}',
        '.shw-converged{margin:0;font-size:12px;line-height:1.5;color:var(--dsw-alias-state-success-primary);}',
        '.shw-stalled{margin:0;font-size:12px;line-height:1.5;color:var(--dsw-alias-state-error-primary);}',
      ].join('\n')

      function GridCanvas(props) {
        const grid = props.grid
        const ref = useRef(null)
        const rows = grid.length
        const cols = grid[0] ? grid[0].length : 0
        const maxSide = Math.max(rows, cols, 1)
        const cellPx = Math.max(4, Math.floor(1200 / maxSide))
        const width = cols * cellPx
        const height = rows * cellPx

        useEffect(function () {
          const canvas = ref.current
          if (!canvas) return
          canvas.width = width
          canvas.height = height
          const ctx = canvas.getContext('2d')
          if (!ctx) return
          ctx.clearRect(0, 0, width, height)
          for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
              const cell = grid[r][c]
              if (cell === 'A' || cell === 'B') {
                ctx.fillStyle = COLORS[cell]
                ctx.fillRect(c * cellPx, r * cellPx, cellPx, cellPx)
              }
            }
          }
        }, [grid, rows, cols, width, height, cellPx])

        return h('canvas', {
          ref: ref,
          className: 'shw-canvas',
          style: { aspectRatio: cols + ' / ' + rows },
          'aria-label': '谢林隔离模型网格',
          'data-cols': cols,
          'data-rows': rows,
        })
      }

      function Workbench() {
        const [params, setParams] = useState(DEFAULT_PARAMS)
        const paramsRef = useRef(DEFAULT_PARAMS)
        const [running, setRunning] = useState(false)
        const [dirty, setDirty] = useState(false)
        const [imported, setImported] = useState(false)
        const [sizeError, setSizeError] = useState('')
        const [seedError, setSeedError] = useState('')
        const [importOpen, setImportOpen] = useState(false)
        const [importText, setImportText] = useState('')
        const [importError, setImportError] = useState('')
        const simRef = useRef(null)
        if (simRef.current === null) {
          const grid = randomGrid(DEFAULT_PARAMS.size, DEFAULT_PARAMS.density, DEFAULT_PARAMS.seed)
          simRef.current = createSim(grid, DEFAULT_PARAMS.tolerance, DEFAULT_PARAMS.seed)
        }
        const [view, setView] = useState(function () {
          const s = simRef.current
          return {
            grid: s.grid,
            stats: s.stats,
            step: s.step,
            totalMoves: s.totalMoves,
            converged: s.converged,
            stalled: s.stalled,
          }
        })

        const publish = useCallback(function () {
          const s = simRef.current
          setView({
            grid: s.grid,
            stats: s.stats,
            step: s.step,
            totalMoves: s.totalMoves,
            converged: s.converged,
            stalled: s.stalled,
          })
        }, [])

        useEffect(function () {
          if (!running) return undefined
          let cancelled = false
          async function run() {
            while (!cancelled && !simRef.current.converged && !simRef.current.stalled) {
              const p = paramsRef.current
              const s = simRef.current
              let done = 0
              while (done < p.stepsPerFrame && !cancelled && !s.converged && !s.stalled) {
                if (p.moveMode === 'single') {
                  const res = stepSingle(s.grid, p.tolerance, s.rng)
                  s.grid = res.grid
                  s.stats = res.stats
                  s.step += 1
                  s.totalMoves += res.moved
                  if (res.stats.unhappy === 0) s.converged = true
                  else if (res.stalled) s.stalled = true
                } else {
                  const snapshot = s.rng.snapshot ? s.rng.snapshot() : null
                  const res = await stepAsync(s.grid, p.tolerance, s.rng, function () { return cancelled })
                  if (res.cancelled || cancelled) {
                    if (snapshot !== null && s.rng.restore) s.rng.restore(snapshot)
                    return
                  }
                  s.grid = res.grid
                  s.stats = res.stats
                  s.step += 1
                  s.totalMoves += res.moved
                  if (res.stats.unhappy === 0) s.converged = true
                  else if (res.moved === 0) s.stalled = true
                }
                done += 1
              }
              publish()
              if (cancelled) return
              if (s.converged || s.stalled) {
                setRunning(false)
                return
              }
              await new Promise(function (resolve) { setTimeout(resolve, Math.max(16, paramsRef.current.delay)) })
            }
          }
          run()
          return function () { cancelled = true }
        }, [running, publish])

        function changeParam(key, value) {
          const prev = paramsRef.current
          if (Object.is(prev[key], value)) return false
          const next = Object.assign({}, prev, { [key]: value })
          paramsRef.current = next
          setParams(next)
          const pauses = key === 'size' || key === 'density' || key === 'seed' || key === 'tolerance' || key === 'moveMode'
          if (running && pauses) setRunning(false)
          if (key === 'size' || key === 'density' || key === 'seed') setDirty(true)
          if (key === 'tolerance') {
            const s = simRef.current
            s.stats = segregationIndex(s.grid, value)
            s.converged = s.stats.unhappy === 0
            s.stalled = s.stats.unhappy > 0 && s.stats.occupied === s.stats.rows * s.stats.cols
            publish()
          }
          return true
        }

        function applySize(raw) {
          const text = String(raw).trim()
          const v = text === '' ? NaN : Number(text)
          const current = paramsRef.current.size
          if (!Number.isFinite(v) || !Number.isInteger(v) || v < 5 || v > MAX_SIZE) {
            setSizeError('网格大小需为 5–' + MAX_SIZE + ' 的整数')
            return current
          }
          setSizeError('')
          if (v !== current) changeParam('size', v)
          return v
        }

        function applySeed(raw) {
          const text = String(raw).trim()
          const v = text === '' ? NaN : Number(text)
          const current = paramsRef.current.seed
          if (!Number.isFinite(v) || !Number.isInteger(v)) {
            setSeedError('随机种子需为整数')
            return current
          }
          setSeedError('')
          if (v !== current) changeParam('seed', v)
          return v
        }

        function reset() {
          const p = paramsRef.current
          const grid = randomGrid(p.size, p.density, p.seed)
          simRef.current = createSim(grid, p.tolerance, p.seed)
          setRunning(false)
          setDirty(false)
          setImported(false)
          publish()
        }

        function toggleRun() {
          const s = simRef.current
          if (s.converged || s.stalled) return
          setRunning(function (r) { return !r })
        }

        function handleImport() {
          let parsed
          try {
            parsed = JSON.parse(importText)
          } catch (err) {
            setImportError('JSON 解析失败：' + (err && err.message ? err.message : String(err)))
            return
          }
          try {
            validateGrid(parsed)
          } catch (err) {
            setImportError(err && err.message ? err.message : String(err))
            return
          }
          const p = paramsRef.current
          const grid = parsed.map(function (row) { return row.slice() })
          simRef.current = createSim(grid, p.tolerance, p.seed)
          setRunning(false)
          setDirty(false)
          setImported(true)
          setImportError('')
          publish()
        }

        const stats = view.stats
        const rowsNow = view.grid.length
        const colsNow = view.grid[0].length
        const isolation = stats.avgRatio === null || stats.avgRatio === undefined
          ? '—'
          : (stats.avgRatio * 100).toFixed(1) + '%'
        const satisfaction = stats.occupied > 0 ? (stats.happy / stats.occupied * 100).toFixed(1) + '%' : '—'
        const statusText = view.stalled
          ? '未收敛（无处可搬）'
          : view.converged
            ? '已收敛'
            : running
              ? '运行中'
              : view.step === 0
                ? '就绪'
                : '已暂停'
        const statusClass = 'shw-status' + (view.stalled ? ' is-error' : view.converged ? ' is-success' : running ? ' is-running' : '')
        const startDisabled = !running && (dirty || view.converged || view.stalled)
        const startLabel = running ? '暂停' : view.stalled ? '未收敛' : view.converged ? '已收敛' : '开始仿真'

        const hintText = dirty
          ? '参数已修改：点击「重置分布」后按新参数生成布局。'
          : imported
            ? '当前为导入网格（' + colsNow + ' × ' + rowsNow + '）；点击「重置分布」会按当前参数重新生成并替换它。'
            : ''

        const statItems = [
          { label: '步数', value: view.step },
          { label: '总迁移次数', value: view.totalMoves },
          { label: '隔离指数', value: isolation },
          { label: '满意比例', value: satisfaction },
          { label: '不满意数量', value: stats.unhappy },
          { label: '总个体数', value: stats.occupied },
        ]

        return h('div', { className: 'shw-root' },
          h('style', null, CSS),
          h('header', { className: 'shw-header' },
            h('div', null,
              h('h1', { className: 'shw-title' }, '谢林隔离模型 · 交互工作台'),
              h('p', { className: 'shw-subtitle' }, '局部规则：同类邻居比例低于阈值就搬家。调参并观察隔离如何自发涌现。')
            ),
            h('span', { className: statusClass, role: 'status', 'aria-live': 'polite' }, statusText)
          ),
          h('div', { className: 'shw-layout' },
            h('section', { className: 'shw-card shw-controls', 'aria-label': '参数与控制' },
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '网格大小'),
                  h('span', { className: 'shw-field-value' }, imported ? colsNow + ' × ' + rowsNow + '（已导入）' : params.size + ' × ' + params.size)
                ),
                h('div', { className: 'shw-seg', role: 'group', 'aria-label': '网格大小预设' },
                  SIZE_PRESETS.map(function (n) {
                    return h('button', {
                      key: n,
                      type: 'button',
                      className: 'shw-seg-btn' + (params.size === n ? ' is-active' : ''),
                      'aria-pressed': params.size === n,
                      onClick: function () {
                        setSizeError('')
                        changeParam('size', n)
                      },
                    }, n + '×' + n)
                  }),
                  h('input', {
                    key: 'size-' + params.size,
                    type: 'number',
                    className: 'shw-size-input',
                    min: 5,
                    max: MAX_SIZE,
                    step: 1,
                    defaultValue: params.size,
                    'aria-label': '自定义网格大小',
                    'aria-invalid': sizeError ? 'true' : 'false',
                    'aria-describedby': sizeError ? 'shw-size-error' : undefined,
                    title: '自定义网格大小（5–' + MAX_SIZE + '）',
                    onChange: function () { if (sizeError) setSizeError('') },
                    onBlur: function (e) {
                      const committed = applySize(e.target.value)
                      e.target.value = String(committed)
                    },
                    onKeyDown: function (e) {
                      if (e.key === 'Enter') e.currentTarget.blur()
                    },
                  })
                ),
                h('p', { className: 'shw-help' }, '网格边长（行 × 列）。可直接点 20×20 / 50×50 / 100×100 预设，或输入 5–120 的自定义大小；修改后点「重置分布」生效。'),
                sizeError ? h('p', { id: 'shw-size-error', className: 'shw-error', role: 'alert' }, sizeError) : null
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '每步搬迁人数'),
                  h('span', { className: 'shw-field-value' }, params.moveMode === 'single' ? '1 人' : '全体一轮')
                ),
                h('div', { className: 'shw-seg', role: 'group', 'aria-label': '每步搬迁人数' },
                  h('button', {
                    type: 'button',
                    className: 'shw-seg-btn' + (params.moveMode === 'single' ? ' is-active' : ''),
                    'aria-pressed': params.moveMode === 'single',
                    onClick: function () { changeParam('moveMode', 'single') },
                  }, '1 人（细步）'),
                  h('button', {
                    type: 'button',
                    className: 'shw-seg-btn' + (params.moveMode === 'round' ? ' is-active' : ''),
                    'aria-pressed': params.moveMode === 'round',
                    onClick: function () { changeParam('moveMode', 'round') },
                  }, '全体一轮')
                ),
                h('p', { className: 'shw-help' },
                  params.moveMode === 'single'
                    ? '每步随机选一个当前不满意者，最多搬一次；步数更多、变化更细。'
                    : '每步让所有当前不满意者各搬一次；与 host 工具 run_schelling 的步数口径一致。'
                )
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '相似性容忍阈值'),
                  h('span', { className: 'shw-field-value' }, params.tolerance.toFixed(2))
                ),
                h('input', {
                  type: 'range',
                  className: 'shw-range',
                  min: 0,
                  max: 1,
                  step: 0.01,
                  value: params.tolerance,
                  'aria-label': '相似性容忍阈值',
                  onChange: function (e) { changeParam('tolerance', Number(e.target.value)) },
                }),
                h('p', { className: 'shw-help' }, '满意门槛 0–1：已占用的上下左右邻居中，同类比例达到该值即满意（0.3 = 30%）。阈值越高，越容易形成大片隔离。')
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '人口密度'),
                  h('span', { className: 'shw-field-value' }, Math.round(params.density * 100) + '%')
                ),
                h('input', {
                  type: 'range',
                  className: 'shw-range',
                  min: 0,
                  max: 1,
                  step: 0.01,
                  value: params.density,
                  'aria-label': '人口密度',
                  onChange: function (e) { changeParam('density', Number(e.target.value)) },
                }),
                h('p', { className: 'shw-help' }, '被 A/B 占用的格子比例，其余为空地（.）。密度越高越拥挤，可搬迁的空格越少。')
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '随机种子'),
                  h('span', { className: 'shw-field-value' }, '整数')
                ),
                h('input', {
                  key: 'seed-' + params.seed,
                  type: 'number',
                  className: 'shw-input',
                  step: 1,
                  defaultValue: params.seed,
                  'aria-label': '随机种子',
                  'aria-invalid': seedError ? 'true' : 'false',
                  'aria-describedby': seedError ? 'shw-seed-error' : undefined,
                  onChange: function () { if (seedError) setSeedError('') },
                  onBlur: function (e) {
                    const committed = applySeed(e.target.value)
                    e.target.value = String(committed)
                  },
                  onKeyDown: function (e) {
                    if (e.key === 'Enter') e.currentTarget.blur()
                  },
                }),
                h('p', { className: 'shw-help' }, '决定初始随机布局和搬迁顺序；相同种子会得到相同布局与可复现的演化轨迹。'),
                seedError ? h('p', { id: 'shw-seed-error', className: 'shw-error', role: 'alert' }, seedError) : null
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '每帧步数'),
                  h('span', { className: 'shw-field-value' }, params.stepsPerFrame + ' 步/帧')
                ),
                h('input', {
                  type: 'range',
                  className: 'shw-range',
                  min: 1,
                  max: 10,
                  step: 1,
                  value: params.stepsPerFrame,
                  'aria-label': '每帧步数',
                  onChange: function (e) { changeParam('stepsPerFrame', Number(e.target.value)) },
                }),
                h('p', { className: 'shw-help' }, '每次画面刷新连续执行多少步；越大动画越快，大网格时单次计算量也越大。')
              ),
              h('div', { className: 'shw-field' },
                h('div', { className: 'shw-field-head' },
                  h('span', null, '帧间延时'),
                  h('span', { className: 'shw-field-value' }, params.delay + ' ms')
                ),
                h('input', {
                  type: 'range',
                  className: 'shw-range',
                  min: 20,
                  max: 500,
                  step: 10,
                  value: params.delay,
                  'aria-label': '帧间延时',
                  onChange: function (e) { changeParam('delay', Number(e.target.value)) },
                }),
                h('p', { className: 'shw-help' }, '两次画面刷新之间等待的毫秒数；越大动画越慢，便于观察每一步的变化。')
              ),
              h('div', { className: 'shw-actions' },
                h('button', { type: 'button', className: 'shw-btn', onClick: reset }, '重置分布'),
                h('button', {
                  type: 'button',
                  className: 'shw-btn shw-btn-primary',
                  disabled: startDisabled,
                  onClick: toggleRun,
                }, startLabel)
              ),
              h('p', { className: 'shw-help' }, '「重置分布」按当前密度与种子重新生成随机布局；「开始仿真」开始或暂停演化。'),
              hintText ? h('p', { className: 'shw-hint', role: 'status' }, hintText) : null,
              h('details', {
                className: 'shw-import',
                open: importOpen,
                onToggle: function (e) { setImportOpen(e.currentTarget.open) },
              },
                h('summary', null, '导入 JSON 网格'),
                h('textarea', {
                  id: 'shw-import-text',
                  className: 'shw-textarea',
                  rows: 5,
                  value: importText,
                  spellCheck: false,
                  placeholder: '[["A","B"],["B","A"]]',
                  'aria-label': 'JSON 网格',
                  'aria-invalid': importError ? 'true' : 'false',
                  'aria-describedby': importError ? 'shw-import-error' : undefined,
                  onChange: function (e) { setImportText(e.target.value) },
                }),
                importError ? h('p', { id: 'shw-import-error', className: 'shw-error', role: 'alert' }, importError) : null,
                h('button', { type: 'button', className: 'shw-btn', onClick: handleImport }, '应用网格')
              )
            ),
            h('section', { className: 'shw-card shw-stage', 'aria-label': '网格与统计' },
              h('div', { className: 'shw-stage-head' },
                h('div', { className: 'shw-legend' },
                  h('span', null, h('i', { className: 'shw-dot shw-dot-a' }), 'A'),
                  h('span', null, h('i', { className: 'shw-dot shw-dot-b' }), 'B'),
                  h('span', null, h('i', { className: 'shw-dot shw-dot-empty' }), '空')
                ),
                h('span', { className: 'shw-grid-meta' }, colsNow + ' × ' + rowsNow + ' 格')
              ),
              h('div', { className: 'shw-canvas-wrap' }, h(GridCanvas, { grid: view.grid })),
              h('div', { className: 'shw-stats' },
                statItems.map(function (item) {
                  return h('div', { className: 'shw-stat', key: item.label },
                    h('span', { className: 'shw-stat-label' }, item.label),
                    h('span', { className: 'shw-stat-value' }, String(item.value))
                  )
                })
              ),
              view.stalled
                ? h('p', { className: 'shw-stalled', role: 'status', 'aria-live': 'polite' }, '未收敛：仍有人不满意，但已没有可搬的候选空格（例如密度过高或满格）。请降低密度、调整阈值/种子后重置分布。')
                : view.converged
                  ? h('p', { className: 'shw-converged', role: 'status', 'aria-live': 'polite' }, '已收敛：没有个体还想搬家。')
                  : null
            )
          )
        )
      }

      function apply(ctx) {
        ctx.slots.inject('main', function () {
          return ctx.slots.register(
            {
              name: 'main',
              key: 'schelling-workbench',
              inject: function () { return { workbench: true } }
            },
            Workbench
          )
        })
        ctx.slots.inject('sidebar.panellist', function () {
          return ctx.slots.register(
            {
              name: 'sidebar.panellist',
              id: 'schelling-workbench',
              order: 60,
              label: function () { return '谢林模型' }
            },
            function WorkbenchIcon(props) {
              const size = (props && props.size) || 16
              return h('span', {
                style: {
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: size,
                  height: size,
                  borderRadius: 3,
                  background: '#d9534f',
                  color: '#fff',
                  fontSize: Math.max(9, Math.round(size * 0.62)),
                  fontWeight: 700,
                  fontFamily: 'sans-serif'
                }
              }, 'S')
            }
          )
        })
      }

      return {
        inject: ['slots'],
        apply: apply,
        core: {
          mulberry32: mulberry32,
          validateGrid: validateGrid,
          sameRatioAt: sameRatioAt,
          segregationIndex: segregationIndex,
          step: step,
          stepSingle: stepSingle,
          runSchelling: runSchelling,
          randomGrid: randomGrid,
          createSim: createSim,
        },
      }
    }
  })
})()
