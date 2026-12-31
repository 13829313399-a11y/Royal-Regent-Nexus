import { afterEach, expect, it } from 'vitest'
import { http } from '@/lib/http'
import {
  defaultScheduleSummaryFilters, downloadScheduleSummary, readFoldedScheduleMembers,
  readScheduleSource, readScheduleSummary, readScheduleSummaryGroup, readScheduleSummaryLocation,
} from '../scheduleSummary'

const original = http.defaults.adapter
afterEach(() => { http.defaults.adapter = original })

it('allows cold full-summary reads including Excel, keeping cancellation and versions scoped', async () => {
  const controller = new AbortController()
  const { signal } = controller
  const factory_id = 'huaxing'
  const point = { batch_id: 'old', source_sheet: 'ITEM', source_row: 7 }
  const filter = { factory_id, queue: 'ALL' as const, customer_code: 'C1', search: '', expected_version: 'v1' }
  const paths: string[] = []
  http.defaults.adapter = async config => {
    const path = config.url!.split('/schedule-summary')[1]
    paths.push(path)
    expect(config.params.factory_id).toBe(factory_id)
    if (path === '/source') {
      expect(config.timeout).toBe(15000)
    } else {
      expect(config.timeout).toBe(60000)
      expect(config.signal).toBe(signal)
      if (['', '/item-group', '/folded-members'].includes(path)) {
        expect(config.params.expected_version).toBe('v1')
      }
      if (path === '/export') {
        expect(config.responseType).toBe('blob')
        controller.abort()
      }
    }
    return { config, data: {}, headers: {}, status: 200, statusText: 'OK' }
  }
  await readScheduleSummary({ ...filter, limit: 50, offset: 0 }, signal)
  await readScheduleSummaryGroup({ ...filter, item_no: 'A', has_inner_box: false }, defaultScheduleSummaryFilters, signal)
  await readFoldedScheduleMembers(factory_id, point, 'v1', signal)
  await readScheduleSummaryLocation(factory_id, point, signal)
  await readScheduleSource(factory_id, point)
  await expect(downloadScheduleSummary(factory_id, signal)).rejects.toMatchObject({ code: 'ERR_CANCELED' })
  expect(paths).toEqual(['', '/item-group', '/folded-members', '/location', '/source', '/export'])
})
