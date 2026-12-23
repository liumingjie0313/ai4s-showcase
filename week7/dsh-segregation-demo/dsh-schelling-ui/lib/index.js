// dsh-schelling-ui —— host 侧半身：no-op，只打一行日志。
// 它的作用：让 dsh 的 client-modules 扫描在启动时于插件树里发现本包，
// 进而按 package.json 的 dsh.client 声明挂载浏览器 bundle lib/client.js。
export const name = 'schelling-ui'

export function apply(ctx) {
  console.log('[dsh-schelling-ui] host plugin loaded!')
}
