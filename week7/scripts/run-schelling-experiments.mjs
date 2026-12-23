import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath, pathToFileURL } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const weekDir = path.resolve(scriptDir, '..')
const hostPath = path.join(weekDir, 'dsh-segregation-demo', 'dsh-segregation', 'index.js')
const uiPath = path.join(weekDir, 'dsh-segregation-demo', 'dsh-schelling-ui', 'lib', 'client.js')

const host = await import(pathToFileURL(hostPath).href)

// Execute the bundled browser client with a tiny loader/React stand-in.
// The module's exported `core` is the exact implementation used by the panel.
let clientSpec
vm.runInNewContext(fs.readFileSync(uiPath, 'utf8'), {
  window: { __ModuleLoader__: { load(spec) { clientSpec = spec } } },
})
if (!clientSpec || clientSpec.id !== 'dsh-schelling-ui') throw new Error('未能装载 UI bundle')
const reactStub = {
  createElement() { return null },
  useState() {},
  useEffect() {},
  useRef() { return { current: null } },
  useCallback(fn) { return fn },
}
const ui = clientSpec.factory((id) => {
  if (id !== 'react') throw new Error(`unexpected module ${id}`)
  return reactStub
})
const core = ui.core

function summarize(stats) {
  return {
    rows: stats.rows,
    cols: stats.cols,
    occupied: stats.occupied,
    isolated: stats.isolated,
    happy: stats.happy,
    unhappy: stats.unhappy,
    avgRatio: stats.avgRatio,
    isolationPct: stats.avgRatio === null ? null : +(stats.avgRatio * 100).toFixed(1),
    satisfactionPct: +(stats.happy / stats.occupied * 100).toFixed(1),
  }
}

function runUi(grid, tolerance, seed, options = {}) {
  const moveMode = options.moveMode ?? 'round'
  const maxSteps = options.maxSteps ?? 500
  let current = grid.map((row) => row.slice())
  let stats = core.segregationIndex(current, tolerance)
  const initialStats = stats
  const rng = core.mulberry32(seed)
  let step = 0
  let totalMoves = 0
  let converged = stats.unhappy === 0
  let stalled = stats.unhappy > 0 && stats.occupied === stats.rows * stats.cols
  const trace = [{ step: 0, unhappy: stats.unhappy, moved: 0 }]

  while (!converged && !stalled && step < maxSteps) {
    const result = moveMode === 'single'
      ? core.stepSingle(current, tolerance, rng)
      : core.step(current, tolerance, rng)
    current = result.grid
    stats = result.stats
    step += 1
    totalMoves += result.moved
    if (stats.unhappy === 0) converged = true
    else if (moveMode === 'single' ? result.stalled : result.moved === 0) stalled = true
    trace.push({ step, unhappy: stats.unhappy, moved: result.moved })
  }

  return {
    moveMode,
    tolerance,
    seed,
    converged,
    stalled,
    steps: step,
    totalMoves,
    initial: summarize(initialStats),
    final: summarize(stats),
    trace,
    initialGrid: grid.map((row) => row.slice()),
    finalGrid: current,
  }
}

function runHost(grid, tolerance, seed, maxSteps = 500) {
  const result = host.runSchelling(grid, tolerance, { maxSteps, seed })
  return {
    ...result,
    initial: summarize(host.segregationIndex(grid, tolerance)),
    final: summarize(result.finalStats),
  }
}

function randomCase(size, density, tolerance, seed, moveMode) {
  const grid = core.randomGrid(size, density, seed)
  return runUi(grid, tolerance, seed, { moveMode, maxSteps: 500 })
}

const goldenGrid = [
  ['A','A','B','.','.','B','B','A','.'],
  ['A','B','.','B','A','.','A','B','.'],
  ['.','B','A','A','B','.','B','A','.'],
  ['A','.','B','.','.','B','A','B','.'],
  ['.','B','A','B','.','A','.','B','A'],
  ['A','B','.','A','A','B','.','B','.'],
  ['B','.','A','.','B','A','.','A','B'],
  ['.','A','B','.','B','.','A','B','.'],
  ['A','.','B','B','.','A','.','B','.'],
  ['B','B','.','A','.','.','B','A','B'],
]

const checkerboard = Array.from({ length: 6 }, (_, r) =>
  Array.from({ length: 6 }, (_, c) => ((r + c) % 2 === 0 ? 'A' : 'B')),
)

const results = {
  metadata: {
    generatedAt: new Date().toISOString(),
    source: 'week7/dsh-segregation-demo (教师预制插件，压缩包原样解出)',
    uiCore: 'window.__ModuleLoader__.load -> factory(require).core',
    hostCore: 'dsh-segregation/index.js exports runSchelling',
    note: 'avgRatio 即隔离指数；satisfactionPct = happy / occupied。',
  },
  E1: randomCase(50, 0.8, 0.3, 42, 'single'),
  E2: [0.5, 0.8, 0.95, 1].map((density) => randomCase(50, density, 0.3, 42, 'round')),
  E3: [0.1, 0.3, 0.5, 0.7].map((tolerance) => randomCase(50, 0.8, tolerance, 42, 'round')),
  E4: {
    host: runHost(checkerboard, 0.8, 42, 100),
    ui: runUi(checkerboard, 0.8, 42, { moveMode: 'round', maxSteps: 100 }),
  },
  E5: {
    host: runHost(goldenGrid, 0.4, 42, 100),
    uiRound: runUi(goldenGrid, 0.4, 42, { moveMode: 'round', maxSteps: 100 }),
    uiSingle: runUi(goldenGrid, 0.4, 42, { moveMode: 'single', maxSteps: 100 }),
  },
}

const sameTraceShape = results.E5.host.trace.length === results.E5.uiRound.trace.length
  && results.E5.host.trace.every((item, i) =>
    item.step === results.E5.uiRound.trace[i].step
    && item.unhappy === results.E5.uiRound.trace[i].unhappy
    && (item.moved ?? 0) === (results.E5.uiRound.trace[i].moved ?? 0))
const sameFinalStats = ['rows', 'cols', 'occupied', 'isolated', 'happy', 'unhappy', 'avgRatio']
  .every((key) => results.E5.host.finalStats[key] === results.E5.uiRound.final[key])
const sameFinalGrid = JSON.stringify(results.E5.host.finalGrid)
  === JSON.stringify(results.E5.uiRound.finalGrid)

results.verification = {
  E5_hostUiRound: {
    sameStepUnhappyTrace: sameTraceShape,
    sameFinalStats,
    sameFinalGrid,
    exactUnderComparableFields: sameTraceShape && sameFinalStats && sameFinalGrid,
    note: '初始 trace 条目在两侧的可选 moved 字段不同：host 省略，UI 写 0；比较时按未搬迁=0 对齐。',
  },
  baselineMatchesLab: {
    E1: results.E1.steps === 437 && results.E1.initial.unhappy === 477
      && results.E1.final.isolationPct === 73.6,
    E2Steps: results.E2.map(x => x.steps).join(',') === '4,5,5,0',
    E2FinalIsolationPct: results.E2.map(x => x.final.isolationPct).join(',') === '80.9,75.8,76.2,48.9',
    E3Steps: results.E3.map(x => x.steps).join(',') === '2,5,6,5',
    E3FinalIsolationPct: results.E3.map(x => x.final.isolationPct).join(',') === '65,75.8,85.4,100',
    E4HostSteps100NotConverged: results.E4.host.steps === 100 && results.E4.host.converged === false,
    E5HostUiRound: sameTraceShape && sameFinalStats && sameFinalGrid,
    E5UiSingle29Steps86_4: results.E5.uiSingle.steps === 29 && results.E5.uiSingle.final.isolationPct === 86.4,
  },
}

const out = path.join(weekDir, 'data', 'schelling-results.json')
fs.mkdirSync(path.dirname(out), { recursive: true })
fs.writeFileSync(out, JSON.stringify(results, null, 2) + '\n', 'utf8')

const compact = (r) => ({
  moveMode: r.moveMode,
  density: r.initial.occupied / (r.initial.rows * r.initial.cols),
  tolerance: r.tolerance,
  seed: r.seed,
  initialUnhappy: r.initial.unhappy,
  initialIsolationPct: r.initial.isolationPct,
  steps: r.steps,
  totalMoves: r.totalMoves,
  converged: r.converged,
  stalled: r.stalled,
  finalIsolationPct: r.final.isolationPct,
  finalSatisfactionPct: r.final.satisfactionPct,
})

console.log(JSON.stringify({
  E1: compact(results.E1),
  E2: results.E2.map(compact),
  E3: results.E3.map(compact),
  E4: {
    host: { steps: results.E4.host.steps, converged: results.E4.host.converged, trace: results.E4.host.trace.map(x => x.unhappy) },
    ui: compact(results.E4.ui),
  },
  E5: {
    host: { steps: results.E5.host.steps, converged: results.E5.host.converged, trace: results.E5.host.trace.map(x => x.unhappy), final: results.E5.host.final },
    uiRound: compact(results.E5.uiRound),
    uiRoundTrace: results.E5.uiRound.trace.map(x => x.unhappy),
    uiSingle: compact(results.E5.uiSingle),
    hostUiRoundExact: results.verification.E5_hostUiRound.exactUnderComparableFields,
  },
  verification: results.verification,
}, null, 2))
