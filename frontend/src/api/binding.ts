// 组件禁止直接调用 window.go.*，一律经此层（AGENTS.md §4.4）。
import {
  AddRoots,
  Ask,
  CancelAsk,
  CancelJob,
  GetAppInfo,
  GetDiagnostics,
  GetSettings,
  HasAPIKey,
  ListRoots,
  OpenFile,
  PickFiles,
  PickFolder,
  RemoveRoot,
  RestartSidecar,
  RevealInExplorer,
  SaveSettings,
  SetAPIKey,
  StartIndex,
  TestLLM
} from '../../wailsjs/go/binding/Binding'
import type { AppInfo, Diagnostics, Root, Settings, TestResult } from '../types/models'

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

  ask(question: string, rootIds: string[], topK: number): Promise<string> {
    return Ask(question, rootIds, topK) as Promise<string>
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
  }
}
