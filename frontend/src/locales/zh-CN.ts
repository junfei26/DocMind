// 唯一年中文案来源（AGENTS.md §4.4 / §8.4-24）。禁止在组件里硬编码用户可见中文。
export const t = {
  appTitle: 'DocMind',
  appSubtitle: '基于你选择的文件回答问题，并给出可点击的出处',

  // 侧栏
  sources: '知识来源',
  addFolder: '添加文件夹',
  addFiles: '添加文件',
  buildIndex: '建立索引',
  reindex: '重建索引',
  noRoots: '还没有添加任何文件或文件夹',
  noRootsHint: '点上面的按钮选择本地文件，内容只在本机解析',
  fileCount: (n: number) => `${n} 个文件`,
  remove: '移除',
  dataDir: '数据目录',
  openLogs: '日志',

  // 引擎状态
  statusStarting: '引擎启动中',
  statusReady: '引擎就绪',
  statusDegraded: '引擎异常，正在恢复',
  statusFailed: '引擎已停止',
  restartEngine: '重启引擎',
  port: '端口',

  // 索引进度
  stageScan: '扫描文件',
  stageParse: '解析内容',
  stageChunk: '切块',
  stageEmbed: '计算向量',
  stagePersist: '写入索引',
  stageDone: '完成',
  indexingDone: (n: number) => `索引完成：${n} 个文件`,
  indexingSkipped: (n: number) => `跳过 ${n} 个文件`,

  // 对话
  emptyTitle: '问点什么',
  emptyHint: '例如：合同里的违约金比例是多少？',
  placeholder: '输入问题，Enter 发送，Shift+Enter 换行',
  send: '发送',
  stop: '停止',
  thinking: '正在检索并整理…',
  noHit: '未在所选文件中找到相关内容。',
  m0Badge: 'M0 · 本地检索摘要（尚未接入大模型）',
  citationsTitle: '参考出处',
  locate: '定位',
  open: '打开',
  score: '相关度',
  copied: '已复制',

  // 错误
  errorTitle: '出错了',
  errorTrace: '追踪号',
  detail: '详情',
} as const
