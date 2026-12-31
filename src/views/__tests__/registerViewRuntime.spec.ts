import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import RegisterView from '../RegisterView.vue'

const registerMock = vi.hoisted(() => vi.fn())
const routerReplaceMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/auth', () => ({
  authApi: {
    register: registerMock,
    organizationCatalog: async () => ({ organizations: [{ id: 'huaxing', name: '华兴', factory_id: 'huaxing', departments: [
      { code: 'shipping', name: '船务部' }, { code: 'engineering', name: '工程部' }, { code: 'pmc-warehouse', name: 'PMC仓库' }, { code: 'warehouse', name: '仓管部' },
    ] }, { id: 'huakang-c', name: '华康C', factory_id: 'huakang-c', departments: [
      { code: 'pmc-warehouse', name: 'PMC仓库' }, { code: 'warehouse', name: '仓管部' },
    ] }] }),
  },
}))

vi.mock('vue-router', () => ({
  onBeforeRouteLeave: vi.fn(),
  useRoute: () => ({ query: {} }),
  useRouter: () => ({
    push: routerReplaceMock,
    replace: routerReplaceMock,
  }),
}))

describe('RegisterView position flow', () => {
  beforeEach(() => {
    registerMock.mockReset()
    registerMock.mockResolvedValue({ status: 'pending', message: '账号申请已提交，请等待管理员审批' })
    routerReplaceMock.mockReset()
  })

  it('offers the four job titles only in Huakang C PMC, without assigning any role', async () => {
    const wrapper = mount(RegisterView)
    await flushPromises()
    await wrapper.get('#register-username').setValue('fabric-employee')
    await wrapper.get('input[autocomplete="name"]').setValue('仓库同事')
    await wrapper.get('input[autocomplete="tel"]').setValue('13800000001')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const org = wrapper.get('#register-organization')
    const dept = wrapper.get('#register-department')
    await org.setValue('huakang-c')
    await dept.setValue('pmc-warehouse')
    const titles = ['布料仓文员', '布料仓主管', '布料半成品仓文员', '布料半成品仓主管']
    const shortcuts = () => wrapper.findAll('.ng-position-suggestions button')
    expect(shortcuts().filter(b => b.text().startsWith('布料')).map(b => b.text())).toEqual(titles)
    for (const title of titles) {
      await shortcuts().find(b => b.text() === title)!.trigger('click')
      expect(wrapper.get<HTMLInputElement>('#register-position').element.value).toBe(title)
    }
    await dept.setValue('warehouse')
    expect(shortcuts().some(b => b.text().startsWith('布料'))).toBe(false)
    expect(wrapper.get<HTMLInputElement>('#register-position').element.value).toBe('')
    await wrapper.get('#register-position').setValue('自填实际职位')
    await org.setValue('huaxing')
    await dept.setValue('pmc-warehouse')
    expect(shortcuts().some(b => b.text().startsWith('布料'))).toBe(false)
    expect(wrapper.get<HTMLInputElement>('#register-position').element.value).toBe('自填实际职位')
    expect(registerMock).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('offers the shipping title in the shipping department without submitting any permission selection', async () => {
    const wrapper = mount(RegisterView)
    await flushPromises()
    await wrapper.get('#register-username').setValue('shipping-clerk')
    await wrapper.get('input[autocomplete="name"]').setValue('船务同事')
    await wrapper.get('input[autocomplete="tel"]').setValue('13800000000')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper.get('#register-organization').setValue('huaxing')
    await wrapper.get('#register-department').setValue('engineering')
    expect(wrapper.text()).not.toContain('船务管理员')
    await wrapper.get('#register-department').setValue('pmc-warehouse')
    expect(wrapper.text()).not.toContain('船务管理员')
    await wrapper.get('#register-department').setValue('shipping')
    const title = wrapper.get<HTMLInputElement>('#register-position')
    expect(title.element.value).toBe('')
    await wrapper.findAll('button').find(button => button.text() === '船务管理员')!.trigger('click')
    expect(title.element.value).toBe('船务管理员')
    await title.setValue('船务文员')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    for (const input of wrapper.findAll('input[type="password"]')) await input.setValue('Strong123')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(registerMock).toHaveBeenCalledWith({
      username: 'shipping-clerk', display_name: '船务同事', phone: '13800000000', email: '',
      factory_id: 'huaxing', org_unit_id: 'huaxing', department: 'shipping', position: '船务文员',
      password: 'Strong123', confirm_password: 'Strong123',
    })
    wrapper.unmount()
  })

  it('submits an arbitrary employee position without replacing it with a system role', async () => {
    const wrapper = mount(RegisterView)
    await flushPromises()

    await wrapper.get('input[autocomplete="username"]').setValue(' tech-001 ')
    await wrapper.get('input[autocomplete="name"]').setValue(' 张三 ')
    await wrapper.get('input[autocomplete="tel"]').setValue(' 13800000000 ')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('select').element.value).toBe('')
    await wrapper.get('select').setValue('huaxing')
    await wrapper.findAll('select')[1]!.setValue('engineering')
    await wrapper.get('input[autocomplete="organization-title"]').setValue(' 工程部技术员 ')

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const passwordInputs = wrapper.findAll('input[type="password"]')
    await passwordInputs[0]!.setValue('Strong123')
    await passwordInputs[1]!.setValue('Strong123')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(registerMock).toHaveBeenCalledWith({
      username: 'tech-001',
      display_name: '张三',
      password: 'Strong123',
      confirm_password: 'Strong123',
      phone: '13800000000',
      email: '',
      factory_id: 'huaxing',
      org_unit_id: 'huaxing',
      department: 'engineering',
      position: '工程部技术员',
    })
    expect(wrapper.text()).toContain('申请已收到')
    expect(wrapper.find('form').exists()).toBe(false)
    wrapper.unmount()
  })
})
