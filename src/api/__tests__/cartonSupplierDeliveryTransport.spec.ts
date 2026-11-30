import { AxiosError } from 'axios'
import { afterEach, describe, expect, it } from 'vitest'
import { http } from '@/lib/http'
import { cartonSupplierPortalApi, type DeliveryImportPreview } from '../cartonSupplierPortal'

const originalAdapter = http.defaults.adapter
afterEach(() => { http.defaults.adapter = originalAdapter })

describe('supplier delivery import transport', () => {
  const file = new File(['delivery workbook'], '华康B2026100074.xlsx', {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  })

  it('keeps the selected Excel file in multipart form through the shared JSON defaults', async () => {
    http.defaults.adapter = async config => {
      expect(config.url).toBe('/carton-supplier/shipments/import-preview')
      expect(config.data).toBeInstanceOf(FormData)
      expect(config.headers.getContentType()).toBe('multipart/form-data')
      expect((config.data as FormData).get('file')).toBe(file)
      return { data: { sha256: 'preview-hash' }, status: 200, statusText: 'OK', headers: {}, config }
    }
    expect(await cartonSupplierPortalApi.previewDeliveryImport(file)).toEqual({ sha256: 'preview-hash' })
  })

  it('preserves the file, reviewed hash and selected note modes during confirmation', async () => {
    const selections = [{ factory_id: 'huakang-b', delivery_note_no: '2026100074', registration_mode: 'EXISTING_RECEIPT' as const }]
    http.defaults.adapter = async config => {
      expect(config.url).toBe('/carton-supplier/shipments/import-confirm')
      expect(config.timeout).toBe(15000)
      expect(config.data).toBeInstanceOf(FormData)
      expect(config.headers.getContentType()).toBe('multipart/form-data')
      const form = config.data as FormData
      expect(form.get('file')).toBe(file)
      expect(form.get('sha256')).toBe('preview-hash')
      expect(JSON.parse(String(form.get('selections')))).toEqual(selections)
      return { data: { shipments: [] }, status: 200, statusText: 'OK', headers: {}, config }
    }
    await cartonSupplierPortalApi.confirmDeliveryImport(file, {
      filename: file.name, sha256: 'preview-hash', row_count: 1, groups: [],
    }, selections)
  })
  it('reports that the result is unknown on a lost save response', async () => {
    http.defaults.adapter = async () => { throw new AxiosError('connection lost', 'ERR_NETWORK') }
    await expect(cartonSupplierPortalApi.confirmDeliveryImport(file, {
      filename: file.name, sha256: 'preview-hash', row_count: 1, groups: [],
    }, [{ factory_id: 'huakang-a', delivery_note_no: 'RETRY-A' }])).rejects.toThrow('本次保存结果待核对')
  })
})


describe('reviewed supplier order identity', () => {
  it('freezes all selected matched rows, including automatic matches, during confirmation', async () => {
    const file = new File(['workbook'], '送货.xlsx')
    const preview: DeliveryImportPreview = { filename: file.name, sha256: 'hash', row_count: 1, groups: [{ factory_id: 'huaxing', delivery_note_no: 'DN-A', destination: '华兴', delivery_date: '2026-09-24', ready: true, issues: [], rows: [{ source_sheet: '明细', source_row: 2, contract_no: 'C', item_no: 'I', packaging_type: '外箱', paper_quality: 'A33', specification: '10*20', delivered_quantity: 5, order_no: 'ORDER-A', child_no: 'ORDER-A/01', order_line_id: 'LINE-A', issue_id: 'ISSUE-A', order_revision: 4, status: 'READY', reason: '已匹配' }] }] }
    http.defaults.adapter = async config => {
      const form = config.data as FormData
      expect(JSON.parse(String(form.get('row_selections')))).toEqual([{ source_sheet: '明细', source_row: 2, order_line_id: 'LINE-A', issue_id: 'ISSUE-A', order_revision: 4 }])
      return { data: { shipments: [] }, status: 200, statusText: 'OK', headers: {}, config }
    }
    await cartonSupplierPortalApi.confirmDeliveryImport(file, preview, [{ factory_id: 'huaxing', delivery_note_no: 'DN-A' }])
  })
})
