import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'
import type { ApiInternalQuote, ApiInternalQuoteCustomer, ApiInternalQuotePricingBaseline, InternalQuoteCreateRequest } from '@/api/internalQuote'
import InternalQuoteBaselineDialog from '@/components/modules/sales/internal-quote/InternalQuoteBaselineDialog.vue'
import InternalQuoteComparisonDialog from '@/components/modules/sales/internal-quote/InternalQuoteComparisonDialog.vue'
import InternalQuoteCreateDialog from '@/components/modules/sales/internal-quote/InternalQuoteCreateDialog.vue'
import InternalQuoteCustomerDialog from '@/components/modules/sales/internal-quote/InternalQuoteCustomerDialog.vue'
import InternalQuoteHome from '@/components/modules/sales/internal-quote/InternalQuoteHome.vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuoteCreatePayload } from '@/types/internalQuoteDesk'
import { rememberWorkingVersion } from '@/lib/internalQuoteWorkingVersions'

const routerPushMock = vi.hoisted(() => vi.fn())
const internalQuoteApiMock = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  listAlternatives: vi.fn(),
  listBatchProducts: vi.fn(),
  getDashboard: vi.fn().mockResolvedValue(null),
  listBusinessOwners: vi.fn(),
  listCustomers: vi.fn(),
  createCustomer: vi.fn(),
  updateCustomer: vi.fn(),
  deleteCustomer: vi.fn(),
  deleteQuote: vi.fn(),
  archiveQuote: vi.fn(),
  restoreQuote: vi.fn(),
  create: vi.fn(),
  cloneDocument: vi.fn(),
  getPricingBaseline: vi.fn(),
  updatePricingBaseline: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerPushMock }),
}))

vi.mock('@/api/internalQuote', () => ({
  internalQuoteApi: internalQuoteApiMock,
}))

function salesSession(
  factoryId = 'huaxing',
  includeBaselinePermissions = false,
  includeCustomerPermission = false,
  includeArchivePermission = false,
): AuthMeResponse {
  const permissions = [
    'internal_quote:read',
    'internal_quote:create',
    'internal_quote:clone',
    ...(includeBaselinePermissions
      ? ['internal_quote:baseline_read', 'internal_quote:baseline_manage']
      : []),
    ...(includeCustomerPermission ? ['internal_quote:customer_manage'] : []),
    ...(includeArchivePermission ? ['internal_quote:archive'] : []),
  ]
  return {
    id: 'sales-user',
    username: 'sales-user',
    display_name: '华兴业务',
    roles: ['业务'],
    permissions,
    grants: [{
      role_id: 'position_sales_business',
      role_code: 'position_sales_business',
      role_name: '业务',
      factory_id: factoryId,
      department: 'sales-business',
      permissions,
      scope_mode: 'cross_factory_read',
      read_permission_codes: ['internal_quote:read'],
      unrestricted_department: true,
      data_scope: 'all',
    }],
    factory_scopes: ['*'],
    department_scopes: ['sales-business'],
    profile: {
      primary_factory_id: factoryId,
      primary_department: 'sales-business',
      position: '业务',
      confirmation_status: 'confirmed',
    },
    authz_mode: 'legacy',
    force_password_change: false,
  }
}

function engineeringSupervisorSession(factoryId = 'huaxing'): AuthMeResponse {
  const permissions = [
    'internal_quote:read',
    'internal_quote:create',
    'internal_quote:clone',
    'internal_quote:customer_manage',
    'internal_quote:engineering_edit',
    'internal_quote:engineering_review',
  ]
  return {
    id: 'engineering-supervisor',
    username: 'engineering-supervisor',
    display_name: '华兴工程主管',
    roles: ['工程主管'],
    permissions,
    grants: [{
      role_id: 'position_engineering_supervisor',
      role_code: 'position_engineering_supervisor',
      role_name: '主管',
      factory_id: factoryId,
      department: 'engineering',
      permissions,
      scope_mode: 'cross_factory_read',
      read_permission_codes: ['internal_quote:read'],
      unrestricted_department: true,
      data_scope: 'all',
    }],
    effective_access: [{
      permission_code: 'internal_quote:customer_manage',
      factory_id: factoryId,
      department: 'engineering',
      effect: 'allow',
      allowed: true,
      source_type: 'role_binding',
      source_ids: ['engineering-supervisor-binding'],
      source_name: '工程主管',
    }],
    factory_scopes: [factoryId],
    department_scopes: ['engineering'],
    profile: {
      primary_factory_id: factoryId,
      primary_department: 'engineering',
      position: '工程主管',
      confirmation_status: 'confirmed',
    },
    authz_mode: 'enforce',
    force_password_change: false,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

function apiQuote(factoryId: string, id: string): ApiInternalQuote {
  return {
    id,
    factory_id: factoryId,
    workshop_code: `${factoryId}-workshop`,
    workshop_name: factoryId,
    quote_no: `IQ-${id}`,
    product_name: `${factoryId}产品`,
    quote_type: 'single',
    batch_id: id,
    batch_quote_no: `IQ-${id}`,
    batch_position: 1,
    batch_size: 1,
    baseline_quote_id: id,
    region_code: 'mainland',
    customer: `${factoryId}客户`,
    qty: 100,
    version_label: 'V1',
    status: 'drafting',
    initiator_department: 'sales-business',
    business_owner_id: `${factoryId}-owner`,
    business_owner_name: `${factoryId}负责人`,
    target_date: '2026-08-01',
    remark: '',
    module_version: 'v2',
    reference_snapshot_id: 'ref-1',
    formula_version: 'v2',
    header_revision: 1,
    cloned_from_quote_id: '',
    archived_by: '',
    archived_at: '',
    archive_reason: '',
    final_release_status: '',
    final_submission_revision: 0,
    final_submission_manifest: {},
    final_submitted_by: '',
    final_submitted_by_name: '',
    final_submitted_at: '',
    final_reviewed_by: '',
    final_reviewed_by_name: '',
    final_reviewed_at: '',
    final_review_comment: '',
    final_release_revision: 0,
    final_release_invalidated_at: '',
    final_release_invalidation_reason: '',
    created_by: 'creator',
    created_by_name: '创建人',
    created_at: '2026-07-18 00:00:00',
    updated_at: '2026-07-18 00:00:00',
    sections: [],
  }
}

function pricingBaseline(factoryId: string, revision = 1): ApiInternalQuotePricingBaseline {
  return {
    factory_id: factoryId,
    workshop_code: `${factoryId}-workshop`,
    workshop_name: factoryId,
    revision,
    source_type: 'custom',
    updated_by: `${factoryId}-supervisor`,
    updated_by_name: `${factoryId}主管`,
    updated_at: '2026-07-20 10:00:00',
    material_prices: [{ material: `${factoryId}-ABS`, grade: '750SW', price_hkd_lb: '9.25' }],
    machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '999' }],
    freight_routes: [{ route_key: 'hk40', route_name: 'HK 40 柜', capacity_key: 'cap_40', freight_hkd: '8000', lifting_hkd: '0' }],
  }
}

function apiCustomer(factoryId: string, name = `${factoryId}客户`, revision = 1): ApiInternalQuoteCustomer {
  return {
    id: `${factoryId}-customer`,
    factory_id: factoryId,
    name,
    revision,
    created_by: 'system',
    created_by_name: '系统迁移',
    created_at: '2026-07-21 10:00:00',
    updated_by: 'system',
    updated_by_name: '系统迁移',
    updated_at: '2026-07-21 10:00:00',
  }
}

const createPayload: InternalQuoteCreatePayload = {
  quoteNo: 'IQ-C-RACE',
  productName: 'C 厂竞态测试产品',
  customer: 'C 厂客户',
  versionLabel: 'V1',
  initiatorDepartment: 'sales-business' as const,
  businessOwnerId: 'huakang-c-owner',
  businessOwner: 'C 厂负责人',
  targetCustomerPrice: 'HKD 10',
  quantity: 100,
  targetDate: '2026-08-31',
  remark: '',
  participatingSections: ['sales', 'engineering', 'assembly'],
}

describe('InternalQuoteHome factory permission boundary', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    routerPushMock.mockReset()
    internalQuoteApiMock.list.mockReset().mockResolvedValue([])
    internalQuoteApiMock.get.mockReset()
    internalQuoteApiMock.listAlternatives.mockReset()
    internalQuoteApiMock.listBatchProducts.mockReset().mockResolvedValue([])
    internalQuoteApiMock.listBusinessOwners.mockReset().mockResolvedValue([])
    internalQuoteApiMock.listCustomers.mockReset().mockImplementation((factoryId: string) => Promise.resolve([apiCustomer(factoryId)]))
    internalQuoteApiMock.createCustomer.mockReset()
    internalQuoteApiMock.updateCustomer.mockReset()
    internalQuoteApiMock.deleteCustomer.mockReset()
    internalQuoteApiMock.deleteQuote.mockReset()
    internalQuoteApiMock.archiveQuote.mockReset()
    internalQuoteApiMock.create.mockReset()
    internalQuoteApiMock.cloneDocument.mockReset()
    internalQuoteApiMock.getPricingBaseline.mockReset()
    internalQuoteApiMock.updatePricingBaseline.mockReset()
  })

  describe.each([
    { factory: 'huaxing', customer: '普通客' },
    { factory: 'huakang-b', customer: 'JustPlay' },
  ] as const)('$customer from home to collaboration', ({ factory, customer }) => {
    it.each([
      { kind: 'single', regions: ['mainland'] },
      { kind: 'single', regions: ['indonesia'] },
      { kind: 'series', regions: ['mainland', 'mainland'] },
      { kind: 'series', regions: ['indonesia', 'indonesia'] },
      { kind: 'series', regions: ['mainland', 'indonesia'] },
      { kind: 'multi_region', regions: ['mainland', 'indonesia'] },
    ])('keeps $kind $regions intact after a rejected create and retry', async ({ kind, regions }) => {
      const pinia = createPinia()
      setActivePinia(pinia)
      useAuthStore().applySession(salesSession(factory))
      useAppStore().setActiveFactory(factory)
      internalQuoteApiMock.listCustomers.mockResolvedValue([apiCustomer(factory, customer)])
      internalQuoteApiMock.listBusinessOwners.mockResolvedValue([{ id: 'owner', username: 'owner', display_name: '业务主管' }])
      const ids = regions.map((_, i) => 'product-' + i)
      internalQuoteApiMock.create
        .mockRejectedValueOnce(new Error('报价号已存在'))
        .mockImplementationOnce(async (request: InternalQuoteCreateRequest) => ({
          ...apiQuote(factory, ids[0]!), customer, created_product_ids: ids, module_version: 'v4',
          quote_no: request.quote_no, quote_type: request.quote_type, batch_size: ids.length,
          region_code: request.products[0]!.region_code, product_name: request.product_name, qty: request.qty,
        }))
      internalQuoteApiMock.listBatchProducts.mockResolvedValue(ids.map((id, i) => ({
        quote_id: id, position: i + 1, region_code: regions[i], header_revision: 1,
      })))
      const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia], stubs: { Teleport: true } } })
      try {
        await flushPromises()
        const click = async (text: string) => {
          await wrapper.findAll('button').find(b => b.text() === text)!.trigger('click')
          await flushPromises()
        }
        await click('新建内部报价')
        const number = wrapper.get('input[placeholder="例如 IQ-HX-2026-0716-06"]')
        await number.setValue('IQ-OLD')
        if (kind !== 'single') await wrapper.get('input[value="' + kind + '"]').setValue(true)
        const target = kind === 'multi_region' ? '默认客人目标价' : '客人目标价'
        await wrapper.get('[aria-label="' + target + '币种"]').setValue('USD')
        await wrapper.get('[aria-label="' + target + '"]').setValue('0.50')
        await wrapper.get('.quote-product-name input').setValue('小熊')
        await wrapper.get('.quote-product-row input[type=number]').setValue('5000')
        if (customer === 'JustPlay') await wrapper.get('[aria-label="第 1 款配件 1名称"]').setValue('小星星')
        if (kind === 'series') {
          await click('新增产品')
          await wrapper.findAll('.quote-product-name input')[1]!.setValue('小兔')
        }
        if (kind !== 'multi_region') {
          for (const [index, region] of regions.entries()) {
            await wrapper.get('[aria-label="第 ' + (index + 1) + ' 款报价地区"]').setValue(region)
          }
        }
        if (regions.length > 1) await wrapper.findAll('.quote-product-row')[1]!.get('input[type=number]').setValue('8200')
        await click('创建并进入协作')
        expect(wrapper.text()).toContain('报价号已存在')
        expect(routerPushMock).not.toHaveBeenCalled()
        await number.setValue('IQ-NEW')
        await click('创建并进入协作')
        expect(internalQuoteApiMock.create).toHaveBeenCalledTimes(2)
        const [first, retry] = internalQuoteApiMock.create.mock.calls.map(([payload]) => payload as InternalQuoteCreateRequest)
        expect(first?.quote_no).toBe('IQ-OLD')
        expect(retry).toEqual({ ...first, quote_no: 'IQ-NEW' })
        expect(retry).toMatchObject({
          factory_id: factory, customer, quote_type: kind, workflow_mode: 'direct_output',
          target_customer_price: 'USD 0.50', business_owner_id: 'owner',
          products: regions.map((region, i) => ({
            product_name: i && kind === 'series' ? '小兔' : '小熊',
            region_code: region, qty: i ? 8200 : 5000,
            ...(customer === 'JustPlay' ? { pricing_components: ['主体', '小星星'] } : {}),
          })),
        })
        if (customer === '普通客') {
          for (const item of retry!.products) expect(item).not.toHaveProperty('pricing_components')
        }
        expect(routerPushMock).toHaveBeenCalledTimes(1)
        expect(routerPushMock.mock.calls[0]![0]).toContain('/product-0/collaboration')
        expect(useInternalQuoteDeskStore().creationReceipts[ids[0]!]).toMatchObject({
          productIds: ids, failed: [], refreshError: '',
        })
      } finally { wrapper.unmount() }
    })
  })

  it.each([false, true])('restores the last working version, or asks when it is archived (%s)', async (archived) => {
    const pinia = createPinia(); setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huaxing')
    const original = { ...apiQuote('huaxing', 'root'), document_quote_id: 'root', product_root_id: 'root' }
    internalQuoteApiMock.list.mockResolvedValue([original])
    internalQuoteApiMock.get.mockResolvedValue({ ...original, id: 'last-version', version_archived: archived, status: 'drafting' })
    internalQuoteApiMock.listAlternatives.mockResolvedValue({ family_id: 'root', items: [
      { quote_id: 'root', product_name: '原产品', scenario_name: '原方案', version_label: 'V1', status: 'drafting', archived: false },
    ] })
    rememberWorkingVersion('sales-user', { id: 'last-version', factoryId: 'huaxing', documentQuoteId: 'root', productRootId: 'root', status: 'drafting' })
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    try {
      await flushPromises()
      // Exercise the actual row open action; no route redirect is installed on explicit links.
      await wrapper.get('.quote-number').trigger('click'); await flushPromises()
      if (archived) {
        expect(routerPushMock).not.toHaveBeenCalled()
        expect(wrapper.get('[aria-label="重新选择工作版本"]').text()).toContain('已归档或不可用')
        await wrapper.get('[aria-label="重新选择工作版本"] button').trigger('click')
        expect(routerPushMock.mock.calls.at(-1)?.[0]).toContain('/root/collaboration')
      } else {
        expect(routerPushMock.mock.calls.at(-1)?.[0]).toContain('/last-version/collaboration')
      }
    } finally { wrapper.unmount() }
  })

  it('shows foreign factories as read-only and restores operations only in the home factory', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const authStore = useAuthStore()
    const appStore = useAppStore()
    authStore.applySession(salesSession())
    appStore.setActiveFactory('huadeng')

    const wrapper = mount(InternalQuoteHome, {
      global: { plugins: [pinia] },
    })

    await flushPromises()

    const createButton = wrapper.findAll('button').find((button) => (
      button.text().includes('新建内部报价')
    ))
    expect(createButton).toBeTruthy()
    expect(createButton!.attributes('disabled')).toBeDefined()
    expect(wrapper.get('.quote-readonly-notice').text()).toContain('华登 · 跨厂只读')
    expect(internalQuoteApiMock.list).toHaveBeenLastCalledWith('huadeng', { page: 1, pageSize: 10 })

    useAppStore().setActiveFactory('huaxing')
    await flushPromises()

    expect(wrapper.find('.quote-readonly-notice').exists()).toBe(false)
    expect(createButton!.attributes('disabled')).toBeUndefined()
    expect(internalQuoteApiMock.list).toHaveBeenLastCalledWith('huaxing', { page: 1, pageSize: 10 })

    useAppStore().setActiveFactory('huakang-c')
    await flushPromises()

    expect(wrapper.get('.quote-readonly-notice').text()).toContain('华康C · 跨厂只读')
    expect(internalQuoteApiMock.list).toHaveBeenLastCalledWith('huakang-c', { page: 1, pageSize: 10 })
  })

  it('shows customer maintenance to local sales and engineering supervisors only', async () => {
    const createdCustomer = apiCustomer('huaxing', '新增客户')
    internalQuoteApiMock.createCustomer.mockResolvedValue(createdCustomer)
    internalQuoteApiMock.updateCustomer.mockResolvedValue(apiCustomer('huaxing', '修改客户', 2))
    internalQuoteApiMock.deleteCustomer.mockResolvedValue(undefined)

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huaxing', false, true))
    useAppStore().setActiveFactory('huaxing')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('.quote-customer-button').trigger('click')
    const dialog = wrapper.findComponent(InternalQuoteCustomerDialog)
    expect(dialog.props('open')).toBe(true)

    dialog.vm.$emit('create', '新增客户')
    await flushPromises()
    expect(internalQuoteApiMock.createCustomer).toHaveBeenCalledWith('huaxing', '新增客户')

    dialog.vm.$emit('update', createdCustomer, '修改客户')
    await flushPromises()
    expect(internalQuoteApiMock.updateCustomer).toHaveBeenCalledWith(
      createdCustomer.id,
      '修改客户',
      createdCustomer.revision,
    )

    dialog.vm.$emit('delete', apiCustomer('huaxing', '修改客户', 2))
    await flushPromises()
    expect(internalQuoteApiMock.deleteCustomer).toHaveBeenCalledWith('huaxing-customer', 2)

    useAppStore().setActiveFactory('huadeng')
    await flushPromises()
    expect(wrapper.findComponent(InternalQuoteCustomerDialog).props('open')).toBe(false)
    expect(wrapper.find('.quote-customer-button').exists()).toBe(false)

    wrapper.unmount()
    const engineeringPinia = createPinia()
    setActivePinia(engineeringPinia)
    useAuthStore().applySession(engineeringSupervisorSession('huaxing'))
    useAppStore().setActiveFactory('huaxing')
    const engineeringWrapper = mount(InternalQuoteHome, { global: { plugins: [engineeringPinia] } })
    await flushPromises()

    expect(engineeringWrapper.find('.quote-customer-button').exists()).toBe(true)
    await engineeringWrapper.get('.quote-customer-button').trigger('click')
    expect(engineeringWrapper.findComponent(InternalQuoteCustomerDialog).props('open')).toBe(true)

    useAppStore().setActiveFactory('huadeng')
    await flushPromises()
    expect(engineeringWrapper.findComponent(InternalQuoteCustomerDialog).props('open')).toBe(false)
    expect(engineeringWrapper.find('.quote-customer-button').exists()).toBe(false)
  })

  it('preserves the confirmed version and shows a conflict without retrying a stale series deletion', async () => {
    const first = apiQuote('huaxing', 'SERIES')
    first.created_by = 'sales-user'
    first.document_product_count = 2
    first.delete_batch_revision = 'initial'
    internalQuoteApiMock.list.mockResolvedValue([first])
    internalQuoteApiMock.deleteQuote.mockRejectedValueOnce(new Error('报价批次已变更，请刷新列表'))
    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huaxing')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()
    await wrapper.get('button[aria-label="删除内部报价"]').trigger('click')
    useInternalQuoteDeskStore().quotes[0]!.deleteBatchRevision = 'newer'
    await wrapper.get('.quote-delete-dialog button.danger').trigger('click')
    await flushPromises()
    expect(internalQuoteApiMock.deleteQuote).toHaveBeenCalledTimes(1)
    expect(internalQuoteApiMock.deleteQuote).toHaveBeenCalledWith('SERIES', 1, 'initial')
    expect(wrapper.get('.quote-delete-error').text()).toContain('报价批次已变更')
    expect(wrapper.text()).toContain('IQ-SERIES')
    wrapper.unmount()
  })

  it('shows quote deletion only to the creator or local sales supervisor and confirms before deleting', async () => {
    const creatorQuote = apiQuote('huaxing', 'DELETE-ME')
    creatorQuote.created_by = 'sales-user'
    creatorQuote.document_product_count = 3
    creatorQuote.delete_batch_revision = 'batch-before-confirmation'
    const copy = { ...apiQuote('huaxing', 'KEEP-COPY'), cloned_from_quote_id: creatorQuote.id }
    internalQuoteApiMock.list
      .mockResolvedValueOnce([creatorQuote, copy])
      .mockResolvedValue([copy])
    internalQuoteApiMock.deleteQuote.mockResolvedValue(undefined)

    const creatorPinia = createPinia()
    setActivePinia(creatorPinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huaxing')
    const creatorWrapper = mount(InternalQuoteHome, { global: { plugins: [creatorPinia] } })
    await flushPromises()

    const deleteButton = creatorWrapper.get('button[aria-label="删除内部报价"]')
    await deleteButton.trigger('click')
    expect(creatorWrapper.get('.quote-delete-dialog').text()).toContain('IQ-DELETE-ME')
    expect(creatorWrapper.get('.quote-delete-dialog').text()).toContain('整单共 3 款产品')
    expect(creatorWrapper.get('.quote-delete-dialog').text()).toContain('独立报价及其附件会保留')
    expect(internalQuoteApiMock.deleteQuote).not.toHaveBeenCalled()

    await creatorWrapper.get('.quote-delete-dialog button.danger').trigger('click')
    await flushPromises()
    expect(internalQuoteApiMock.deleteQuote).toHaveBeenCalledWith('DELETE-ME', 1, 'batch-before-confirmation')
    expect(creatorWrapper.find('.quote-delete-dialog').exists()).toBe(false)
    expect(creatorWrapper.text()).toContain('IQ-KEEP-COPY')
    expect(creatorWrapper.text()).not.toContain('IQ-DELETE-ME')
    creatorWrapper.unmount()

    const supervisorQuote = apiQuote('huaxing', 'SUPERVISOR-DELETE')
    supervisorQuote.created_by = 'another-user'
    internalQuoteApiMock.list.mockResolvedValue([supervisorQuote])
    const supervisorPinia = createPinia()
    setActivePinia(supervisorPinia)
    useAuthStore().applySession(salesSession('huaxing', false, false, true))
    useAppStore().setActiveFactory('huaxing')
    const supervisorWrapper = mount(InternalQuoteHome, { global: { plugins: [supervisorPinia] } })
    await flushPromises()
    expect(supervisorWrapper.find('button[aria-label="删除内部报价"]').exists()).toBe(true)
    supervisorWrapper.unmount()

    const ownerPinia = createPinia()
    setActivePinia(ownerPinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huaxing')
    const ownerWrapper = mount(InternalQuoteHome, { global: { plugins: [ownerPinia] } })
    await flushPromises()
    expect(ownerWrapper.find('button[aria-label="删除内部报价"]').exists()).toBe(false)
  })

  it('offers archival to the local sales supervisor and requires a reason', async () => {
    internalQuoteApiMock.list.mockResolvedValue([apiQuote('huaxing', 'ARCHIVE-ME')])
    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huaxing', false, false, true))
    useAppStore().setActiveFactory('huaxing')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('button[aria-label="归档报价并保留审计记录"]').trigger('click')
    expect(wrapper.text()).toContain('归档整单报价')
    const confirmButton = wrapper.findAll('.quote-archive-dialog footer button')
      .find((button) => button.text().includes('确认归档'))!
    await confirmButton.trigger('click')

    expect(wrapper.text()).toContain('请填写归档或恢复原因')
    expect(internalQuoteApiMock.archiveQuote).not.toHaveBeenCalled()
  })

  it('offers whole-quote restoration on archived homepage rows', async () => {
    internalQuoteApiMock.list.mockResolvedValue([{ ...apiQuote('huaxing', 'RESTORE-ME'), status: 'archived' }])
    const pinia = createPinia(); setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huaxing', false, false, true))
    useAppStore().setActiveFactory('huaxing')
    const restore = vi.spyOn(useInternalQuoteDeskStore(), 'restoreQuote').mockResolvedValue(undefined)
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()
    await wrapper.get('button[aria-label="恢复整单报价"]').trigger('click')
    const dialog = wrapper.get('.quote-archive-dialog')
    await dialog.get('textarea').setValue('客户继续报价')
    await dialog.findAll('button').find(b => b.text() === '确认恢复整单')!.trigger('click')
    await flushPromises()
    expect(restore).toHaveBeenCalledWith('RESTORE-ME', 1, '客户继续报价')
    expect(internalQuoteApiMock.archiveQuote).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('selects multiple quotes for comparison and clears the selection on factory switch', async () => {
    internalQuoteApiMock.list.mockImplementation((factoryId: string) => Promise.resolve(
      factoryId === 'huaxing'
        ? [apiQuote('huaxing', 'COMPARE-A'), apiQuote('huaxing', 'COMPARE-B')]
        : [],
    ))
    internalQuoteApiMock.get.mockImplementation((quoteId: string) => Promise.resolve(apiQuote('huaxing', quoteId)))

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    const appStore = useAppStore()
    appStore.setActiveFactory('huaxing')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    const compareButton = wrapper.get('.quote-compare-button')
    expect(compareButton.attributes('disabled')).toBeDefined()
    const selectors = wrapper.findAll('.quote-select-cell input')
    expect(selectors).toHaveLength(2)
    await selectors[0].setValue(true)
    await selectors[1].setValue(true)

    expect(compareButton.attributes('disabled')).toBeUndefined()
    expect(compareButton.text()).toContain('2/5')
    await compareButton.trigger('click')
    await flushPromises()
    const comparisonDialog = wrapper.findComponent(InternalQuoteComparisonDialog)
    expect(comparisonDialog.props('open')).toBe(true)
    expect(comparisonDialog.props('quotes').map((quote: { id: string }) => quote.id)).toEqual([
      'COMPARE-A',
      'COMPARE-B',
    ])

    appStore.setActiveFactory('huadeng')
    await flushPromises()
    expect(comparisonDialog.props('open')).toBe(false)
    expect(wrapper.get('.quote-compare-button').text()).toContain('0/5')
  })

  it('ignores slow foreign responses and keeps create locked until home-factory owners are ready', async () => {
    const foreignQuotes = deferred<ApiInternalQuote[]>()
    const foreignOwners = deferred<Array<{ id: string; username: string; display_name: string }>>()
    const homeOwners = deferred<Array<{ id: string; username: string; display_name: string }>>()
    internalQuoteApiMock.list.mockImplementation((factoryId: string) => (
      factoryId === 'huadeng'
        ? foreignQuotes.promise
        : Promise.resolve([apiQuote('huaxing', 'HOME')])
    ))
    internalQuoteApiMock.listBusinessOwners.mockImplementation((factoryId: string) => (
      factoryId === 'huadeng' ? foreignOwners.promise : homeOwners.promise
    ))

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huadeng')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    useAppStore().setActiveFactory('huaxing')
    await flushPromises()
    const store = useInternalQuoteDeskStore()
    const createButton = wrapper.findAll('button').find((button) => button.text().includes('新建内部报价'))!
    expect(store.quotes.map((quote) => quote.id)).toEqual(['HOME'])
    expect(store.businessOwners).toEqual([])
    expect(createButton.attributes('disabled')).toBeDefined()

    homeOwners.resolve([{ id: 'home-owner', username: 'home', display_name: '本厂负责人' }])
    await flushPromises()
    expect(createButton.attributes('disabled')).toBeUndefined()
    expect(store.businessOwners.map((owner) => owner.id)).toEqual(['home-owner'])

    foreignQuotes.resolve([apiQuote('huadeng', 'FOREIGN')])
    foreignOwners.resolve([{ id: 'foreign-owner', username: 'foreign', display_name: '外厂负责人' }])
    await flushPromises()
    expect(store.currentFactoryId).toBe('huaxing')
    expect(store.quotes.map((quote) => quote.id)).toEqual(['HOME'])
    expect(store.businessOwners.map((owner) => owner.id)).toEqual(['home-owner'])
  })

  it('clears home-factory rows immediately when switching to a slow foreign factory', async () => {
    const foreignQuotes = deferred<ApiInternalQuote[]>()
    const foreignOwners = deferred<Array<{ id: string; username: string; display_name: string }>>()
    internalQuoteApiMock.list.mockImplementation((factoryId: string) => (
      factoryId === 'huaxing'
        ? Promise.resolve([apiQuote('huaxing', 'HOME')])
        : foreignQuotes.promise
    ))
    internalQuoteApiMock.listBusinessOwners.mockImplementation((factoryId: string) => (
      factoryId === 'huaxing'
        ? Promise.resolve([{ id: 'home-owner', username: 'home', display_name: '本厂负责人' }])
        : foreignOwners.promise
    ))

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory('huaxing')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()
    expect(useInternalQuoteDeskStore().quotes.map((quote) => quote.id)).toEqual(['HOME'])

    useAppStore().setActiveFactory('huakang-d')
    await wrapper.vm.$nextTick()
    expect(useInternalQuoteDeskStore().quotes).toEqual([])
    expect(wrapper.find('.quote-readonly-notice').text()).toContain('华康D · 跨厂只读')
    expect(wrapper.find('.quote-number').exists()).toBe(false)

    foreignQuotes.resolve([])
    foreignOwners.resolve([])
    await flushPromises()
  })

  it.each([
    ['huakang-c', 'C-QUOTE'],
    ['huakang-d', 'D-QUOTE'],
  ] as const)('keeps %s in quote detail navigation', async (factoryId, quoteId) => {
    internalQuoteApiMock.list.mockImplementation((factoryId: string) =>
      Promise.resolve([apiQuote(factoryId, quoteId)]),
    )
    internalQuoteApiMock.listBusinessOwners.mockResolvedValue([])

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession())
    useAppStore().setActiveFactory(factoryId)
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('.quote-number').trigger('click')

    expect(routerPushMock).toHaveBeenCalledWith(
      `/modules/sales-business/internal-quote-desk/${quoteId}/collaboration?factory=${factoryId}`,
    )
  })

  it('uses the factory returned by a successful create when opening collaboration', async () => {
    internalQuoteApiMock.list.mockResolvedValue([])
    internalQuoteApiMock.listBusinessOwners.mockResolvedValue([
      { id: 'huakang-c-owner', username: 'c-owner', display_name: 'C 厂负责人' },
    ])
    internalQuoteApiMock.create.mockResolvedValue(apiQuote('huakang-c', 'C-CREATED'))

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huakang-c'))
    useAppStore().setActiveFactory('huakang-c')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('.quote-new-button').trigger('click')
    wrapper.findComponent(InternalQuoteCreateDialog).vm.$emit('confirm', createPayload)
    await flushPromises()

    expect(routerPushMock).toHaveBeenCalledWith(
      '/modules/sales-business/internal-quote-desk/C-CREATED/collaboration?factory=huakang-c',
    )
    expect(useInternalQuoteDeskStore().quotes.map((quote) => quote.id)).toEqual(['C-CREATED'])
  })

  it.each(['create', 'clone'] as const)(
    'drops a stale C-factory %s response after a C to D to C switch',
    async (mode) => {
      const operation = deferred<ApiInternalQuote>()
      internalQuoteApiMock.list.mockImplementation((factoryId: string) => Promise.resolve(
        factoryId === 'huakang-c' ? [apiQuote('huakang-c', 'C-SOURCE')] : [],
      ))
      internalQuoteApiMock.listBusinessOwners.mockImplementation((factoryId: string) => Promise.resolve(
        factoryId === 'huakang-c'
          ? [{ id: 'huakang-c-owner', username: 'c-owner', display_name: 'C 厂负责人' }]
          : [],
      ))
      internalQuoteApiMock.create.mockReturnValue(operation.promise)
      internalQuoteApiMock.cloneDocument.mockReturnValue(operation.promise)

      const pinia = createPinia()
      setActivePinia(pinia)
      useAuthStore().applySession(salesSession('huakang-c'))
      const appStore = useAppStore()
      appStore.setActiveFactory('huakang-c')
      const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
      await flushPromises()

      if (mode === 'create') {
        await wrapper.get('.quote-new-button').trigger('click')
      }
      else {
        await wrapper.get('button[aria-label="复制报价"]').trigger('click')
      }
      wrapper.findComponent(InternalQuoteCreateDialog).vm.$emit('confirm', createPayload)
      await Promise.resolve()
      expect(mode === 'create' ? internalQuoteApiMock.create : internalQuoteApiMock.cloneDocument).toHaveBeenCalledTimes(1)

      appStore.setActiveFactory('huakang-d')
      await flushPromises()
      appStore.setActiveFactory('huakang-c')
      await flushPromises()

      operation.resolve(apiQuote('huakang-c', mode === 'create' ? 'C-CREATED' : 'C-CLONED'))
      await flushPromises()

      expect(routerPushMock).not.toHaveBeenCalled()
      expect(useInternalQuoteDeskStore().quotes.map((quote) => quote.id)).toEqual(['C-SOURCE'])
      expect(wrapper.findComponent(InternalQuoteCreateDialog).props('open')).toBe(false)
    },
  )

  it('closes and clears a baseline dialog and ignores its stale ABA load response', async () => {
    const staleBaseline = deferred<ApiInternalQuotePricingBaseline>()
    internalQuoteApiMock.getPricingBaseline.mockReturnValue(staleBaseline.promise)
    internalQuoteApiMock.listBusinessOwners.mockResolvedValue([
      { id: 'huakang-c-owner', username: 'c-owner', display_name: 'C 厂负责人' },
    ])

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huakang-c', true))
    const appStore = useAppStore()
    appStore.setActiveFactory('huakang-c')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('.quote-baseline-button').trigger('click')
    expect(wrapper.findComponent(InternalQuoteBaselineDialog).props('open')).toBe(true)

    appStore.setActiveFactory('huakang-d')
    await wrapper.vm.$nextTick()
    expect(wrapper.findComponent(InternalQuoteBaselineDialog).props('open')).toBe(false)
    wrapper.findComponent(InternalQuoteBaselineDialog).vm.$emit('save', {
      revision: 1,
      workshop_name: '华康C',
      material_prices: [],
      machine_prices: [],
    })
    await flushPromises()
    expect(internalQuoteApiMock.updatePricingBaseline).not.toHaveBeenCalled()

    appStore.setActiveFactory('huakang-c')
    await flushPromises()
    staleBaseline.resolve(pricingBaseline('huakang-c'))
    await flushPromises()

    const store = useInternalQuoteDeskStore()
    expect(store.pricingBaseline).toBeNull()
    expect(store.pricingBaselineFactoryId).toBe('')
    expect(wrapper.findComponent(InternalQuoteBaselineDialog).props('open')).toBe(false)
  })

  it('does not apply a stale baseline update after switching C to D to C', async () => {
    const staleUpdate = deferred<ApiInternalQuotePricingBaseline>()
    internalQuoteApiMock.getPricingBaseline.mockResolvedValue(pricingBaseline('huakang-c'))
    internalQuoteApiMock.updatePricingBaseline.mockReturnValue(staleUpdate.promise)

    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().applySession(salesSession('huakang-c', true))
    const appStore = useAppStore()
    appStore.setActiveFactory('huakang-c')
    const wrapper = mount(InternalQuoteHome, { global: { plugins: [pinia] } })
    await flushPromises()

    await wrapper.get('.quote-baseline-button').trigger('click')
    await flushPromises()
    wrapper.findComponent(InternalQuoteBaselineDialog).vm.$emit('save', {
      revision: 1,
      workshop_name: '华康C',
      material_prices: [{ material: 'C-ABS', grade: '750SW', price_hkd_lb: '10.00' }],
      machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '1000' }],
      freight_routes: [{ route_key: 'hk40', route_name: '香港 40 柜', capacity_key: 'cap_40' as const, freight_hkd: '8200', lifting_hkd: '1200' }],
    })
    await Promise.resolve()
    expect(internalQuoteApiMock.updatePricingBaseline).toHaveBeenCalledWith(
      'huakang-c',
      'huakang-c-workshop',
      expect.any(Object),
    )

    appStore.setActiveFactory('huakang-d')
    await flushPromises()
    appStore.setActiveFactory('huakang-c')
    await flushPromises()
    staleUpdate.resolve(pricingBaseline('huakang-c', 2))
    await flushPromises()

    expect(useInternalQuoteDeskStore().pricingBaseline).toBeNull()
    expect(wrapper.findComponent(InternalQuoteBaselineDialog).props('open')).toBe(false)
  })
})
