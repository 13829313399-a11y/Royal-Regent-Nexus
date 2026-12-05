import { afterEach, describe, expect, it } from 'vitest'
import { fabricInventorySetupApi } from '@/api/fabricInventorySetup'
import { fabricLegacyStockApi } from '@/api/fabricLegacyStock'
import { fabricMasterApi } from '@/api/fabricMaster'
import { http } from '@/lib/http'

const adapter = http.defaults.adapter
afterEach(() => { http.defaults.adapter = adapter })

describe('fabric workbook uploads through the shared HTTP client', () => {
  const inventoryPath = '/warehouse-operations/fabric/inventory-setup'
  it.each([
    ['opening preview', inventoryPath + '/preview'],
    ['opening confirmation', inventoryPath + '/import'],
    ['legacy stock preview', '/warehouse-operations/fabric/legacy-stock/preview'],
    ['location file preview', '/fabric-warehouse/master/locations/file-preview'],
  ] as const)('keeps the file and fields in %s', async (action, path) => {
    const file = new File(['sample workbook'], 'stock.xlsx')
    const body = new FormData()
    body.set('factory_id', 'huakang-c')
    body.set('file', file)
    body.set('cutoff', '2026-11-22')
    body.set('source_no', 'STOCK-OPEN-1122')
    const signal = new AbortController().signal
    let sent = false
    http.defaults.adapter = async config => {
      sent = true
      expect(config.url).toBe(path)
      expect(config.headers.get('Content-Type')).toBe('multipart/form-data')
      expect(config.data).toBeInstanceOf(FormData)
      expect(config.data.get('factory_id')).toBe('huakang-c')
      expect(config.data.get('file')).toBe(file)
      if (action.startsWith('opening')) {
        expect(config.data.get('cutoff')).toBe('2026-11-22')
        expect(config.data.get('source_no')).toBe('STOCK-OPEN-1122')
      }
      if (action === 'opening confirmation') {
        expect(config.data.get('token')).toBe('preview-token')
        expect(config.data.get('request_id')).toBe('request-id')
        expect(config.data.get('confirmed')).toBe('true')
      }
      if (action === 'legacy stock preview') expect(config.signal).toBe(signal)
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
    }
    switch (action) {
      case 'opening preview': await fabricInventorySetupApi.preview(body); break
      case 'opening confirmation':
        body.set('token', 'preview-token')
        body.set('request_id', 'request-id')
        body.set('confirmed', 'true')
        await fabricInventorySetupApi.apply(body)
        break
      case 'legacy stock preview': await fabricLegacyStockApi.preview(file, signal); break
      case 'location file preview': await fabricMasterApi.previewLocationFile(file); break
    }
    expect(sent).toBe(true)
  })
})
