import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useAppStore } from '@/stores/app'
import { pdfRenameApi } from '@/api/pdfRename'
import { spreadsheetMergeApi } from '@/api/spreadsheetMerge'
import ToolCenterView from '@/views/ToolCenterView.vue'
import { navigationGroups } from '@/data/enterpriseMock'
import {
  documentTools,
  operationLabels,
  type Job,
  type Source,
} from '@/api/documentTools'

vi.mock('@/features/document-tools/PdfCanvas.vue', () => ({
  default: { template: '<div data-pdf-preview />', props: ['url'] },
}))
const routeState = reactive<{ name: string; query: Record<string, string> }>({ name: 'shared-tool-center', query: { factory: 'group' } })
const routerPush = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({
  useRoute: () => routeState,
  useRouter: () => ({ push: routerPush, replace: async ({ query }: { query: Record<string, string> }) => { routeState.query = query } }),
}))
const job: Job = {
  id: 'inspect-1',
  source_id: 'source-1',
  source_name: 'source.pdf',
  operation: 'inspect',
  execution_status: 'succeeded',
  quality_status: 'passed',
  stage: 'inspect',
  completed_units: 1,
  total_units: 1,
  revision: 1,
  options: {},
  summary: {},
  created_at: '2026-09-08T08:00:00Z',
  cancel_requested: false,
  artifacts: [],
}
const source: Source = {
  id: 'source-1',
  original_name: 'source.pdf',
  detected_type: 'pdf',
  inspection_status: 'succeeded',
  inspection_job_id: 'inspect-1',
  manifest: {
    pages: [
      {
        page_index: 0,
        display_page_number: 1,
        width_pt: 600,
        height_pt: 1200,
        rotation: 0,
      },
    ],
    supported_operations: ['pdf_to_word', 'pdf_to_excel', 'pdf_split'],
  },
  artifacts: [
    {
      id: 'original',
      role: 'source',
      format: 'pdf',
      filename: 'source.pdf',
      size: 12,
      revision: 1,
    },
  ],
}
const wrappers: VueWrapper[] = []
const render = () => {
  const wrapper = mount(ToolCenterView)
  wrappers.push(wrapper)
  return wrapper
}
async function upload(wrapper: VueWrapper, files: File[]) {
  Object.defineProperty(wrapper.get('input[type=file]').element, 'files', {
    configurable: true,
    value: files,
  })
  await wrapper.get('input[type=file]').trigger('change')
  await flushPromises()
}
beforeEach(() => {
  routerPush.mockReset()
  setActivePinia(createPinia())
  routeState.query = { factory: 'group' }
  vi.spyOn(spreadsheetMergeApi, 'templates').mockResolvedValue([])
  vi.spyOn(pdfRenameApi, 'getPdfRenameRules').mockResolvedValue({ rules: [], limits: { max_files: 50, max_file_bytes: 20 * 1024 * 1024, max_batch_bytes: 200 * 1024 * 1024 } })
  vi.spyOn(documentTools, 'capabilities').mockResolvedValue({
    operations: Object.entries(operationLabels).map(([id, label]) => ({
      id: id as keyof typeof operationLabels,
      label,
      available: true,
    })),
    worker: { online: true },
    translation: { offline_available: true, online_available: true, online_model: 'test-model' },
    limits: { max_file_bytes: 20 * 1024 * 1024, max_pages: 500 },
  })
  vi.spyOn(documentTools, 'jobs').mockResolvedValue({
    items: [],
    total: 0,
    page: 1,
    page_size: 20,
  })
  vi.spyOn(documentTools, 'source').mockResolvedValue(source)
  vi.spyOn(documentTools, 'job').mockResolvedValue(job)
  vi.spyOn(documentTools, 'upload').mockResolvedValue({
    source_id: source.id,
    inspection_job_id: job.id,
  })
  vi.spyOn(documentTools, 'issues').mockResolvedValue({
    items: [],
    total: 0,
    page: 1,
    page_size: 25,
  })
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('public tool center', () => {
  it.each([
    ['failed', '文档读取失败'],
    ['cancelled', '文档读取已取消'],
    ['awaiting_input', '等待输入文档密码'],
  ] as const)('shows the actual inspection state for %s Office files', async (status, title) => {
    vi.mocked(documentTools.source).mockResolvedValue({
      ...source, detected_type: 'xlsx', original_name: 'orders.xlsx',
      inspection_status: status, manifest: {},
      artifacts: [{ ...source.artifacts[0]!, format: 'xlsx', filename: 'orders.xlsx' }],
    })
    vi.mocked(documentTools.job).mockResolvedValue({ ...job, execution_status: status })
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [new File(['test'], 'orders.xlsx')])
    expect(wrapper.get('.dt-preview-empty h3').text()).toBe(title)
    expect(wrapper.get('.dt-preview-empty').text()).not.toContain('正在读取文档')
    expect(wrapper.get('.dt-preview-empty a').text()).toContain('下载原文')
  })

  it.each(['group', 'huaxing'] as const)('retires collaborative filling while retaining online documents in %s', async (factory) => {
    useAppStore().setActiveFactory(factory)
    routeState.query = { factory, tool: 'collaborative-sheets' }
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).not.toContain('协同填表')
    expect(wrapper.get('.dt-desk').isVisible()).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text() === '我的任务')).toBe(true)
    await wrapper.findAll('button').find(button => button.text() === '在线文档')!.trigger('click')
    expect(routerPush).toHaveBeenCalledWith({ path: '/online-documents', query: { factory } })
  })

  it('opens spreadsheet merging for every factory and preserves factory context on return', async () => {
    useAppStore().setActiveFactory('huakang-c')
    routeState.query = { factory: 'huakang-c', tool: 'spreadsheet-merge' }
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label="表格转换与合并"]').isVisible()).toBe(true)
    expect(wrapper.find('input[aria-label="上传文档"]').exists()).toBe(false)
    expect((wrapper.get('.dt-desk').element as HTMLElement).style.display).toBe('none')
    await wrapper.findAll('button').find(button => button.text() === '返回文档转换')!.trigger('click')
    await flushPromises()
    expect(routeState.query).toEqual({ factory: 'huakang-c' })
    expect(wrapper.find('[aria-label="表格转换与合并"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="上传文档"]').exists()).toBe(true)
  })
  it.each(['group', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-c', 'huakang-d'] as const)('does not expose or mount renaming in %s, even with a deep link', async (factory) => {
    useAppStore().setActiveFactory(factory)
    routeState.query = { factory, tool: 'pdf-batch-rename' }
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).not.toContain('批量改名')
    expect(pdfRenameApi.getPdfRenameRules).not.toHaveBeenCalled()
    expect(wrapper.find('[aria-label="华兴 PDF 批量改名"]').exists()).toBe(false)
    expect(wrapper.get('.dt-desk').isVisible()).toBe(true)
  })

  it('adds Huaxing renaming, keeps conversion selections, and closes the rename workspace on factory change', async () => {
    useAppStore().setActiveFactory('huaxing')
    routeState.query = { factory: 'huaxing' }
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [new File(['document'], 'source.pdf')])
    await wrapper.get('.dt-tools button:last-child').trigger('click')
    await flushPromises()
    expect(routeState.query.tool).toBe('pdf-batch-rename')
    expect(pdfRenameApi.getPdfRenameRules).toHaveBeenCalledWith('huaxing', expect.any(AbortSignal))
    expect((wrapper.get('.dt-desk').element as HTMLElement).style.display).toBe('none')
    expect(wrapper.get('[aria-label="华兴 PDF 批量改名"]').isVisible()).toBe(true)
    await wrapper.findAll('button').find(button => button.text() === '返回文档转换')!.trigger('click')
    await flushPromises()
    expect(routeState.query.tool).toBeUndefined()
    // Check v-show directly: jsdom can cache computed display across toggles.
    expect((wrapper.get('.dt-desk').element as HTMLElement).style.display).toBe('')
    expect(wrapper.get('.dt-document-bar').text()).toContain('source.pdf')
    await wrapper.get('.dt-tools button:last-child').trigger('click')
    await flushPromises()
    useAppStore().setActiveFactory('group')
    await flushPromises()
    // The previous URL must survive the guard until the destination is confirmed.
    expect(routeState.query).toEqual({ factory: 'huaxing', tool: 'pdf-batch-rename' })
    routeState.query = { factory: 'group', tool: 'pdf-batch-rename', from: 'home' }
    await flushPromises()
    expect(routeState.query).toEqual({ factory: 'group', from: 'home' })
    expect(wrapper.find('[aria-label="华兴 PDF 批量改名"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('批量改名')
  })

  it('opens the restored Huaxing deep link directly', async () => {
    useAppStore().setActiveFactory('huaxing')
    routeState.query = { factory: 'huaxing', tool: 'pdf-batch-rename' }
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label="华兴 PDF 批量改名"]').isVisible()).toBe(true)
  })

  it('offers one ZIP for a completed multi-file PDF split opened from recent jobs', async () => {
    const piece = { ...source.artifacts[0]!, role: 'result', filename: 'split-001.pdf' }
    const split = { ...job, id: 'split-job', operation: 'pdf_split', artifacts: [
      piece, { ...piece, id: 'second', filename: 'split-002.pdf' },
      { ...piece, id: 'report', role: 'report', format: 'json', filename: 'report.json' },
    ] }
    vi.mocked(documentTools.jobs).mockResolvedValue({ items: [split], total: 1, page: 1, page_size: 20 })
    vi.mocked(documentTools.job).mockResolvedValue(split)
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('a[download]').exists()).toBe(false)
    Object.assign(wrapper.get('.dt-tasks-dialog').element, { close: vi.fn() })
    await wrapper.get('.dt-recent-task button').trigger('click')
    await flushPromises()
    const link = wrapper.get('.dt-result-actions a[download]')
    expect(link.text()).toBe('批量下载（2 个 PDF）')
    expect(link.attributes('href')).toBe('/api/tools/jobs/split-job/split-files.zip')
    expect(wrapper.get('.dt-result-actions').text()).toContain('split-002.pdf')
  })
  it('uses the measured middle workspace width for comparison and leaves comparison when it narrows', async () => {
    const observers: Array<{
      callback: ResizeObserverCallback
      observed: Element[]
    }> = []
    vi.stubGlobal(
      'ResizeObserver',
      class {
        callback: ResizeObserverCallback
        observed: Element[] = []
        constructor(callback: ResizeObserverCallback) {
          this.callback = callback
          observers.push(this)
        }
        observe(element: Element) {
          this.observed.push(element)
        }
        unobserve() {}
        disconnect() {}
      },
    )
    vi.mocked(documentTools.job).mockResolvedValue({
      ...job,
      operation: 'pdf_to_excel',
    })
    vi.spyOn(documentTools, 'result').mockResolvedValue({
      schema_version: 1,
      source_type: 'pdf',
      pages: [],
      tables: [],
      blocks: [],
      issues: [],
      total_cells: 0,
      offset: 0,
      limit: 200,
    })
    const wrapper = render()
    await flushPromises()
    const resize = async (middleWidth: number) => {
      const target = wrapper.get('.dt-main').element
      const observer = observers.find((entry) =>
        entry.observed.includes(target),
      )!
      observer.callback(
        [
          { target: wrapper.element, contentRect: { width: 1400 } },
          { target, contentRect: { width: middleWidth } },
        ] as unknown as ResizeObserverEntry[],
        observer as unknown as ResizeObserver,
      )
      await flushPromises()
    }
    await resize(730)
    await upload(wrapper, [new File(['pdf'], 'source.pdf')])
    const comparisonButton = () =>
      wrapper.findAll('[role=tab]').find((button) => button.text() === '对照')
    expect(comparisonButton()).toBeUndefined()
    expect(wrapper.get('.dt-document-content').classes()).not.toContain(
      'comparing',
    )
    expect(
      wrapper
        .findAll('[role=tab]')
        .find((button) => button.text() === '结果')!
        .attributes('aria-selected'),
    ).toBe('true')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '专注模式')!
      .trigger('click')
    await resize(1100)
    await comparisonButton()!.trigger('click')
    expect(wrapper.get('.dt-document-content').classes()).toContain('comparing')
    await resize(900)
    expect(comparisonButton()).toBeUndefined()
    expect(wrapper.get('.dt-document-content').classes()).not.toContain(
      'comparing',
    )
    expect(
      wrapper
        .findAll('[role=tab]')
        .find((button) => button.text() === '结果')!
        .attributes('aria-selected'),
    ).toBe('true')
  })
  it.each(['docx', 'pdf'] as const)(
    'offers regional recognition only for a PDF source, even when %s has a PDF preview',
    async (kind) => {
      const completed = {
        ...job,
        operation: kind === 'pdf' ? 'pdf_to_excel' : 'word_to_excel',
      }
      vi.mocked(documentTools.job).mockResolvedValue(completed)
      vi.mocked(documentTools.source).mockResolvedValue({
        ...source,
        detected_type: kind,
        original_name: `source.${kind}`,
        artifacts: [
          { ...source.artifacts[0]!, role: 'preview', format: 'pdf' },
        ],
      })
      vi.spyOn(documentTools, 'result').mockResolvedValue({
        schema_version: 1,
        source_type: kind,
        pages: [],
        tables: [],
        blocks: [],
        issues: [],
        total_cells: 0,
        offset: 0,
        limit: 200,
      })
      const wrapper = render()
      await flushPromises()
      await upload(wrapper, [new File(['document'], `source.${kind}`)])
      await wrapper
        .findAll('.dt-view-tabs button')
        .find((button) => button.text() === '原文')!
        .trigger('click')
      expect(wrapper.find('[data-pdf-preview]').exists()).toBe(true)
      const recognition = wrapper
        .findAll('.dt-view-tabs button')
        .find((button) => button.text() === '框选重新识别')
      expect(Boolean(recognition)).toBe(kind === 'pdf')
    },
  )

  it('retains a selected source and its queue after a minute of idle capability refreshes', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    vi.mocked(documentTools.capabilities).mockResolvedValue({
      operations: [],
      worker: { online: false },
      limits: { max_file_bytes: 1024, max_pages: 10 },
    })
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [new File(['pdf'], 'source.pdf')])
    await wrapper.findAll('.dt-tools button')[1]!.trigger('click')
    await vi.advanceTimersByTimeAsync(65000)
    await flushPromises()
    expect(vi.mocked(documentTools.capabilities).mock.calls.length).toBeGreaterThanOrEqual(
      4,
    )
    expect(wrapper.find('.dt-document-bar').text()).toContain('source.pdf')
    expect(wrapper.find('.dt-file').text()).toContain('source.pdf')
    expect(
      wrapper.findAll('.dt-tools button')[1]!.attributes('aria-pressed'),
    ).toBe('true')
    expect(wrapper.find('.dt-drop').exists()).toBe(false)
  })
  it('separates initial status loading from an actual conversion submission', async () => {
    let finish!: (
      value: Awaited<ReturnType<typeof documentTools.capabilities>>,
    ) => void
    vi.mocked(documentTools.capabilities).mockReturnValue(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('.dt-generate button').text()).toContain('读取服务状态')
    expect(wrapper.get('.dt-generate button').text()).not.toContain('正在提交')
    finish({
      operations: [],
      worker: { online: true },
      limits: { max_file_bytes: 1024, max_pages: 1 },
    })
    await flushPromises()
    expect(wrapper.get('.dt-generate button').text()).toContain('生成文档')
  })

  it('refreshes offline capabilities at low frequency without resetting the selected tool or file queue', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    const offline = {
      operations: Object.entries(operationLabels).map(([id, label]) => ({
        id: id as keyof typeof operationLabels,
        label,
        available: true,
      })),
      worker: { online: false },
      limits: { max_file_bytes: 1024, max_pages: 1 },
    }
    vi.mocked(documentTools.capabilities)
      .mockResolvedValueOnce(offline)
      .mockResolvedValue({ ...offline, worker: { online: true } })
    const wrapper = render()
    await flushPromises()
    await wrapper.findAll('.dt-tools button')[2]!.trigger('click')
    await upload(wrapper, [new File(['x'], 'invalid.txt')])
    expect(wrapper.text()).toContain('后台处理服务暂未在线')
    await vi.advanceTimersByTimeAsync(15001)
    await flushPromises()
    expect(documentTools.capabilities).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).not.toContain('后台处理服务暂未在线')
    expect(
      wrapper.findAll('.dt-tools button')[2]!.attributes('aria-pressed'),
    ).toBe('true')
    expect(wrapper.findAll('.dt-file')).toHaveLength(1)
    expect(wrapper.find('.dt-file').text()).toContain('invalid.txt')
  })
  it('places the shared toolbar between main and cross-factory navigation', () => {
    const labels = navigationGroups.map((group) => group.label)
    expect(labels.indexOf('TOOLS')).toBe(labels.indexOf('MAIN') + 1)
    expect(labels.indexOf('TOOLS')).toBeLessThan(
      labels.indexOf('CROSS FACTORY'),
    )
    expect(
      navigationGroups.find((group) => group.label === 'TOOLS')?.items,
    ).toContainEqual(
      expect.objectContaining({
        label: '公共工具栏',
        to: '/tools',
        preserveFactory: true,
      }),
    )
  })

  it('keeps the authenticated route and exposes document tools plus spreadsheet merging without invented history', async () => {
    const routerSource = readFileSync(
      join(process.cwd(), 'src/router/index.ts'),
      'utf8',
    )
    expect(routerSource).toMatch(/path: '\/tools',[\s\S]*?requiresAuth: true/)
    expect(routerSource).toContain(
      "component: () => import('@/views/ToolCenterView.vue')",
    )

    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('公共工具栏')
    expect(wrapper.text()).toContain('文档翻译、转换与精确分页')
    expect(
      wrapper.find('input[type="file"]').attributes('multiple'),
    ).toBeDefined()
    expect(wrapper.findAll('.dt-tools button')).toHaveLength(11)
    expect(wrapper.text()).toContain('还没有任务')
    expect(wrapper.findAll('.dt-task')).toHaveLength(0)
  })

  it('preserves Excel translation preferences across upload and sends only translation options', async () => {
    vi.mocked(documentTools.source).mockResolvedValue({ ...source, detected_type: 'xlsx', original_name: 'book.xlsx', manifest: { sheets: ['Sheet1'] } })
    const create = vi.spyOn(documentTools, 'create').mockResolvedValue({ job_id: 'translation-1' })
    const wrapper = render()
    await flushPromises()
    await wrapper.findAll('.dt-tools button').find(button => button.text() === operationLabels.excel_translate)!.trigger('click')
    await wrapper.get('.dt-translation-intro [aria-label="翻译方向"]').setValue('en_to_zh')
    await wrapper.get('.dt-translation-intro [aria-label="翻译方式"]').setValue('online')
    await upload(wrapper, [new File(['xlsx'], 'book.xlsx')])
    expect(wrapper.get('.dt-translation-intro [aria-label="翻译方向"]').element).toHaveProperty('value', 'en_to_zh')
    expect(wrapper.get('.dt-translation-intro [aria-label="翻译方式"]').element).toHaveProperty('value', 'online')
    await wrapper.get('.dt-generate button').trigger('click')
    await flushPromises()
    expect(create).toHaveBeenCalledWith(source.id, 'excel_translate', { translation_direction: 'en_to_zh', translation_engine: 'online', sheets: ['Sheet1'] }, expect.any(String))
  })

  it('offers the image translator with the actual factory context', async () => {
    useAppStore().setActiveFactory('group')
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('a.dt-image-translation-link').attributes('href'))
      .toBe('/image-translation/?factory=group')
    useAppStore().setActiveFactory('huaxing')
    await flushPromises()
    expect(wrapper.get('a.dt-image-translation-link').attributes('href'))
      .toBe('/image-translation/?factory=huaxing')
    routeState.query = { factory: 'huaxing' }
    await flushPromises()
    expect(wrapper.findAll('.dt-tools button')).toHaveLength(12)
  })

  it('keeps a failed file independent while uploading the next file', async () => {
    vi.mocked(documentTools.upload)
      .mockRejectedValueOnce(new Error('文件损坏'))
      .mockResolvedValueOnce({
        source_id: source.id,
        inspection_job_id: job.id,
      })
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [
      new File(['bad'], 'broken.pdf'),
      new File(['pdf'], 'source.pdf'),
    ])
    expect(documentTools.upload).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('.dt-file')).toHaveLength(2)
    expect(wrapper.findAll('.dt-file')[0]!.text()).toContain('文件损坏')
    expect(wrapper.text()).toContain('source.pdf')
    expect(wrapper.find('[data-pdf-preview]').exists()).toBe(true)
  })

  it('does not silently switch a mismatched tool and blocks generation', async () => {
    const wrapper = render()
    await flushPromises()
    await wrapper.findAll('.dt-tools button')[0]!.trigger('click')
    await upload(wrapper, [new File(['pdf'], 'source.pdf')])
    expect(
      wrapper.findAll('.dt-tools button')[0]!.attributes('aria-pressed'),
    ).toBe('true')
    expect(wrapper.text()).toContain('此文件不适用 Word → PDF')
    expect(
      wrapper.get('.dt-generate button').attributes('disabled'),
    ).toBeDefined()
  })

  it('creates an asynchronous conversion with operation-specific options', async () => {
    vi.spyOn(documentTools, 'create').mockResolvedValue({ job_id: 'convert-1' })
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [new File(['pdf'], 'source.pdf')])
    await wrapper.get('.dt-generate button').trigger('click')
    await flushPromises()
    expect(documentTools.create).toHaveBeenCalledWith(
      'source-1',
      'pdf_to_excel',
      expect.objectContaining({
        preserve_merges: true,
        numeric_locale: 'preserve_ambiguous',
      }),
      expect.any(String),
    )
    expect(wrapper.text()).toContain('任务已在后台开始')
  })

  it.each(['groups', 'extract'])('previews Chinese page groups and submits ASCII separators for %s', async (splitMode) => {
    vi.mocked(documentTools.source).mockResolvedValue({
      ...source,
      manifest: {
        ...source.manifest,
        pages: Array.from({ length: 42 }, (_, index) => ({
          ...source.manifest.pages![0]!,
          page_index: index,
          display_page_number: index + 1,
        })),
      },
    })
    const create = vi.spyOn(documentTools, 'create').mockResolvedValue({ job_id: 'split-1' })
    const wrapper = render()
    await flushPromises()
    await upload(wrapper, [new File(['pdf'], 'source.pdf')])
    await wrapper.findAll('.dt-tools button').find(button => button.text() === 'PDF 精确分页')!.trigger('click')
    const options = wrapper.get('.dt-options')
    await options.get('select').setValue(splitMode)
    await options.get('textarea').setValue('1-10；11-20；21-30；31-42')
    const groups = options.findAll('.dt-group')
    expect(groups).toHaveLength(4)
    expect(groups[0]!.text()).toBe('文件 1：1、2、3、4、5、6、7、8、9、10')
    expect(groups[3]!.text()).toBe('文件 4：31、32、33、34、35、36、37、38、39、40、41、42')
    expect(options.find('[role="alert"]').exists()).toBe(false)
    await wrapper.get('.dt-generate button').trigger('click')
    await flushPromises()
    expect(create).toHaveBeenCalledWith(source.id, 'pdf_split', expect.objectContaining({
      split_mode: splitMode,
      groups: '1-10;11-20;21-30;31-42',
    }), expect.any(String))
    expect(wrapper.text()).toContain('任务已在后台开始')
  })

  it('reports unavailable workers without fake completion progress', async () => {
    vi.mocked(documentTools.capabilities).mockResolvedValue({
      operations: [],
      worker: { online: false },
      limits: { max_file_bytes: 1024, max_pages: 10 },
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('后台处理服务暂未在线')
    expect(wrapper.find('progress').exists()).toBe(false)
  })
})
