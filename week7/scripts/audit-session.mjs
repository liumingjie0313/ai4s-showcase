import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { fileURLToPath } from 'node:url'

const dshHome = process.env.DSH_HOME
const sessionId = process.env.DSH_SESSION_ID
if (!dshHome || !sessionId) throw new Error('DSH_HOME / DSH_SESSION_ID 不可用')

const sessionsRoot = path.join(dshHome, 'sessions')
let logPath = null
for (const workspaceDir of fs.readdirSync(sessionsRoot)) {
  const candidate = path.join(sessionsRoot, workspaceDir, sessionId, 'session.v4.jsonl.zstd')
  if (fs.existsSync(candidate)) {
    logPath = candidate
    break
  }
}
if (!logPath) throw new Error(`找不到当前会话日志：${sessionId}`)

const raw = zlib.zstdDecompressSync(fs.readFileSync(logPath)).toString('utf8')
const events = raw.trim().split('\n').map((line) => JSON.parse(line))
const ofType = (type) => events.filter((event) => event.type === type)

const turns = [...new Set(ofType('turn/start').map((event) => event.data.turn))]
const completedTurns = ofType('turn/end').map((event) => event.data.turn)
const steps = [...new Set(ofType('step/start').map((event) => `${event.data.turn}/${event.data.step}`))]

const assistant = ofType('assistant/message')
const sumTokens = {}
for (const key of ['inputTokens', 'outputTokens', 'cacheReadTokens', 'cacheWriteTokens', 'totalTokens']) {
  sumTokens[key] = assistant.reduce((sum, event) => sum + (event.data.usage?.[key] ?? 0), 0)
}

const callById = new Map()
for (const event of ofType('tool/call')) {
  callById.set(event.data.callId, {
    name: event.data.name,
    time: event.time,
    turn: event.data.turn,
    step: event.data.step,
  })
}
const resultById = new Map()
for (const event of ofType('tool/result')) {
  resultById.set(event.data.turn + '/' + event.data.step + '/' + event.data.message.toolCallId, event)
}

const callsByTool = {}
let completedToolMs = 0
let completedToolCalls = 0
const unmatchedCalls = []
for (const [callId, call] of callById) {
  callsByTool[call.name] = (callsByTool[call.name] ?? 0) + 1
  const resultEvent = resultById.get(`${call.turn}/${call.step}/${callId}`)
  if (!resultEvent) {
    unmatchedCalls.push({ name: call.name, turn: call.turn, step: call.step })
    continue
  }
  completedToolMs += Math.max(0, resultEvent.time - call.time)
  completedToolCalls += 1
}

const stepStarts = new Map(ofType('step/start').map((event) =>
  [`${event.data.turn}/${event.data.step}`, event.time]))
let modelMs = 0
const stepUsage = []
for (const event of assistant) {
  const key = `${event.data.turn}/${event.data.step}`
  const start = stepStarts.get(key)
  if (start !== undefined) modelMs += Math.max(0, event.time - start)
  stepUsage.push({
    turn: event.data.turn,
    step: event.data.step,
    time: event.time,
    totalTokens: event.data.usage?.totalTokens ?? 0,
    outputTokens: event.data.usage?.outputTokens ?? 0,
  })
}
const topStepsByTokens = stepUsage
  .slice()
  .sort((a, b) => b.totalTokens - a.totalTokens)
  .slice(0, 5)

const summary = {
  snapshot: {
    capturedAt: new Date().toISOString(),
    sessionId,
    logFile: logPath,
    eventCount: events.length,
    lastEventSeq: events.at(-1)?.seq ?? null,
    note: '会话仍在进行，这是执行脚本时的只读快照；后续工具调用会继续增加。',
  },
  turns: { started: turns.length, completed: completedTurns.length, startedIds: turns },
  steps: steps.length,
  assistantMessages: assistant.length,
  tokens: sumTokens,
  timing: {
    modelMs,
    completedToolMs,
    completedToolCalls,
    definition: 'modelMs = 每个 step/start 到对应 assistant/message 的墙上时间；completedToolMs = tool/call 到同 callId 的 tool/result。',
    caveat: '子代理按异步工具处理，其后台工作时间不完全包含在 tool/call 的即时返回跨度内。',
  },
  callsByTool,
  unmatchedCalls,
  topStepsByTokens,
}

const out = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'data', 'trajectory-summary.json')
fs.writeFileSync(out, JSON.stringify(summary, null, 2) + '\n', 'utf8')
console.log(JSON.stringify(summary, null, 2))
