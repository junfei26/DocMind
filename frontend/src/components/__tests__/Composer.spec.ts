// Composer 单测（工作单 P2-3 §4.2）。纯 UI 组件，不依赖 Wails。
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import Composer from '../Composer.vue'

function mountComposer(props: { disabled?: boolean; pending?: boolean } = {}) {
  return mount(Composer, {
    props: { disabled: props.disabled ?? false, pending: props.pending ?? false }
  })
}

describe('Composer', () => {
  it('Enter_发送_去掉首尾空白并清空输入框', async () => {
    const wrapper = mountComposer()
    const textarea = wrapper.find('textarea')
    await textarea.setValue('  问题  ')
    await textarea.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('send')).toEqual([['问题']])
    expect(textarea.element.value).toBe('')
  })

  it('Shift_Enter_只换行_不发送', async () => {
    const wrapper = mountComposer()
    const textarea = wrapper.find('textarea')
    await textarea.setValue('问题')
    await textarea.trigger('keydown', { key: 'Enter', shiftKey: true })
    expect(wrapper.emitted('send')).toBeUndefined()
  })

  it('纯空白_发送按钮禁用_Enter 不发送', async () => {
    const wrapper = mountComposer()
    const textarea = wrapper.find('textarea')
    await textarea.setValue('   ')
    const btn = wrapper.find('.dm-composer__action')
    expect((btn.element as HTMLButtonElement).disabled).toBe(true)
    await textarea.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('send')).toBeUndefined()
  })

  it('disabled_时_Enter 不发送', async () => {
    const wrapper = mountComposer({ disabled: true })
    const textarea = wrapper.find('textarea')
    await textarea.setValue('问题')
    await textarea.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('send')).toBeUndefined()
  })

  it('pending_显示停止按钮_点击发出 cancel_不显示发送', async () => {
    const wrapper = mountComposer({ pending: true })
    const buttons = wrapper.findAll('button')
    expect(buttons).toHaveLength(1)
    expect(buttons[0]!.text()).toBe('停止')
    await buttons[0]!.trigger('click')
    expect(wrapper.emitted('cancel')).toHaveLength(1)
    expect(wrapper.emitted('send')).toBeUndefined()
  })
})
