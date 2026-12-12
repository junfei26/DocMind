// CitationCard 单测（工作单 P2-3 §4.1）。只 mock api/binding 适配层。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import CitationCard from '../CitationCard.vue'
import type { Citation } from '../../types/models'

const apiMock = vi.hoisted(() => ({
  revealInExplorer: vi.fn(),
  openFile: vi.fn(),
  openWithApplication: vi.fn(),
  readPreview: vi.fn()
}))
vi.mock('../../api/binding', () => ({ api: apiMock }))

function citationFixture(): Citation {
  return {
    index: 1,
    chunk_id: '9f2c',
    root_id: '0193',
    rel_path: '合同/采购合同.pdf',
    abs_path: 'D:\\docs\\合同\\采购合同.pdf',
    display_name: '采购合同.pdf',
    locator: 'p12',
    title_path: '合同 > 第三条',
    snippet: '违约金按合同总额的 0.5%/日 计算。',
    score: 0.82
  }
}

function findButton(wrapper: ReturnType<typeof mount>, text: string) {
  const btn = wrapper.findAll('button').find((b) => b.text() === text)
  expect(btn, `找不到按钮「${text}」`).toBeDefined()
  return btn!
}

describe('CitationCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('渲染_序号_文件名_定位符_相似度_片段_相对路径_齐全', () => {
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() } })
    const text = wrapper.text()
    expect(text).toContain('[1]')
    expect(text).toContain('采购合同.pdf')
    expect(text).toContain('p12')
    expect(text).toContain('82%')
    expect(text).toContain('违约金按合同总额的 0.5%/日 计算。')
    expect(text).toContain('合同/采购合同.pdf')
  })

  it('点击定位_调用_revealInExplorer_一次且传_abs_path', async () => {
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() } })
    await findButton(wrapper, '定位').trigger('click')
    expect(apiMock.revealInExplorer).toHaveBeenCalledTimes(1)
    expect(apiMock.revealInExplorer).toHaveBeenCalledWith('D:\\docs\\合同\\采购合同.pdf')
    expect(apiMock.openFile).not.toHaveBeenCalled()
  })

  it('点击打开_调用_openFile_一次且传_abs_path', async () => {
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() } })
    await findButton(wrapper, '打开').trigger('click')
    expect(apiMock.openFile).toHaveBeenCalledTimes(1)
    expect(apiMock.openFile).toHaveBeenCalledWith('D:\\docs\\合同\\采购合同.pdf')
  })

  it('点击预览_调用_readPreview_一次且传_abs_path', async () => {
    apiMock.readPreview.mockResolvedValueOnce({
      kind: 'text',
      mime: 'text/plain; charset=utf-8',
      text: '预览内容',
      size: 12,
      truncated: false
    })
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() }, attachTo: document.body })
    await findButton(wrapper, '预览').trigger('click')
    await flushPromises()
    expect(apiMock.readPreview).toHaveBeenCalledTimes(1)
    expect(apiMock.readPreview).toHaveBeenCalledWith('D:\\docs\\合同\\采购合同.pdf')
    expect(document.body.textContent).toContain('预览内容')
    wrapper.unmount()
  })

  it('点击选择应用_调用_openWithApplication_一次且传_abs_path', async () => {
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() } })
    await findButton(wrapper, '选择应用…').trigger('click')
    expect(apiMock.openWithApplication).toHaveBeenCalledTimes(1)
    expect(apiMock.openWithApplication).toHaveBeenCalledWith('D:\\docs\\合同\\采购合同.pdf')
    expect(apiMock.openFile).not.toHaveBeenCalled()
  })

  it('调用失败_渲染错误文本_不抛未捕获异常', async () => {
    apiMock.revealInExplorer.mockRejectedValueOnce(new Error('E_INPUT_INVALID: 路径未授权'))
    const wrapper = mount(CitationCard, { props: { citation: citationFixture() } })
    await findButton(wrapper, '定位').trigger('click')
    await flushPromises()
    const err = wrapper.find('.dm-cite__error')
    expect(err.exists()).toBe(true)
    expect(err.text()).toContain('E_INPUT_INVALID')
  })
})
