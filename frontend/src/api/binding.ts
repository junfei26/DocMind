// 组件禁止直接调用 window.go.*，一律经此层（AGENTS.md §4.4）。
import {
  AddRoots,
  Ask,
  CancelAsk,
  GetAppInfo,
  GetDiagnostics,
  ListRoots,
  OpenFile,
  PickFiles,
  PickFolder,
  RemoveRoot,
  RestartSidecar,
  RevealInExplorer,
  StartIndex
} from '../../wailsjs/go/binding/Binding'
import type { AppInfo, Diagnostics, Root } from '../types/models'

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

  restartSidecar(): Promise<void> {
    return RestartSidecar() as Promise<void>
  },

  revealInExplorer(path: string): Promise<void> {
    return RevealInExplorer(path) as Promise<void>
  },

  openFile(path: string): Promise<void> {
    return OpenFile(path) as Promise<void>
  }
}
