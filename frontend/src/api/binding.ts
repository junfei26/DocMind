// 组件禁止直接调用 window.go.*，一律经此层（AGENTS.md §4.4）。
import {
  AddRoots,
  Ask,
  CancelAsk,
  CancelJob,
  CreateSession,
  DeleteSession,
  DownloadAudioModel,
  GetAppInfo,
  GetAudioModelStatus,
  GetDiagnostics,
  GetSettings,
  HasAPIKey,
  ListMessages,
  ListRoots,
  ListSessions,
  OpenFile,
  OpenFileWith,
  OpenWithApplication,
  PickFiles,
  PickFolder,
  ReadPreview,
  RemoveRoot,
  RenameSession,
  RestartSidecar,
  RevealInExplorer,
  SaveSettings,
  SetAPIKey,
  StartIndex,
  TestLLM
} from '../../wailsjs/go/binding/Binding'
import type {
  AppInfo,
  AudioModelStatus,
  Diagnostics,
  Message,
  PreviewData,
  Root,
  Session,
  Settings,
  TestResult
} from '../types/models'

export const api = {
  getAppInfo(): Promise<AppInfo> {
    return GetAppInfo() as Promise<AppInfo>
  },

  getDiagnostics(): Promise<Diagnostics> {
    return GetDiagnostics() as Promise<Diagnostics>
  },

  async pickFiles(): Promise<string[]> {
    const paths = (await PickFiles()) as string[] | null
    return paths ?? []
  },

  async pickFolder(): Promise<string> {
    const path = (await PickFolder()) as string | null
    return path ?? ''
  },

  listRoots(): Promise<Root[]> {
    return ListRoots() as Promise<Root[]>
  },

  addRoots(paths: string[]): Promise<Root[]> {
    return AddRoots(paths) as Promise<Root[]>
  },

  removeRoot(id: string): Promise<void> {
    return RemoveRoot(id) as Promise<void>
  },

  startIndex(rootIds: string[]): Promise<string> {
    return StartIndex(rootIds) as Promise<string>
  },

  ask(question: string, rootIds: string[], topK: number, sessionId: string): Promise<string> {
    return Ask(question, rootIds, topK, sessionId) as Promise<string>
  },

  // ---- 会话（P2-1b；生成器签名见 wailsjs/go/binding/Binding.d.ts） ----

  createSession(): Promise<Session> {
    return CreateSession() as Promise<Session>
  },

  listSessions(limit: number): Promise<Session[]> {
    return ListSessions(limit) as Promise<Session[]>
  },

  renameSession(sessionId: string, title: string): Promise<void> {
    return RenameSession(sessionId, title) as Promise<void>
  },

  deleteSession(sessionId: string): Promise<void> {
    return DeleteSession(sessionId) as Promise<void>
  },

  listMessages(sessionId: string, limit: number): Promise<Message[]> {
    return ListMessages(sessionId, limit) as Promise<Message[]>
  },

  cancelAsk(messageId: string): Promise<void> {
    return CancelAsk(messageId) as Promise<void>
  },

  cancelJob(jobId: string): Promise<void> {
    return CancelJob(jobId) as Promise<void>
  },

  restartSidecar(): Promise<void> {
    return RestartSidecar() as Promise<void>
  },

  revealInExplorer(path: string): Promise<void> {
    return RevealInExplorer(path) as Promise<void>
  },

  openFile(path: string): Promise<void> {
    return OpenFile(path) as Promise<void>
  },

  openFileWith(path: string): Promise<void> {
    return OpenFileWith(path) as Promise<void>
  },

  openWithApplication(path: string): Promise<void> {
    return OpenWithApplication(path) as Promise<void>
  },

  readPreview(path: string): Promise<PreviewData> {
    return ReadPreview(path) as Promise<PreviewData>
  },

  // ---- 设置页（工作单 P2-1 §3.1；生成器签名见 wailsjs/go/binding/Binding.d.ts） ----

  getSettings(): Promise<Settings> {
    return GetSettings() as Promise<Settings>
  },

  saveSettings(settings: Settings): Promise<void> {
    return SaveSettings(settings as unknown as Parameters<typeof SaveSettings>[0])
  },

  // key 传空字符串 = 删除该 provider 的凭据（Go 侧语义，工作单 §4.3-4）
  setApiKey(provider: string, key: string): Promise<void> {
    return SetAPIKey(provider, key)
  },

  hasApiKey(provider: string): Promise<boolean> {
    return HasAPIKey(provider) as Promise<boolean>
  },

  testLLM(provider: string): Promise<TestResult> {
    return TestLLM(provider) as Promise<TestResult>
  },

  getAudioModelStatus(name: string): Promise<AudioModelStatus> {
    return GetAudioModelStatus(name) as Promise<AudioModelStatus>
  },

  downloadAudioModel(name: string): Promise<AudioModelStatus> {
    return DownloadAudioModel(name) as Promise<AudioModelStatus>
  }
}
