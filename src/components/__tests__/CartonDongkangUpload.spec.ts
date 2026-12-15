import { expect, it } from 'vitest'
import { http } from '@/lib/http'
import { compareDongkang } from '@/api/cartonDongkang'

it('sends both statements as multipart fields through the shared JSON client', async () => {
  const original = http.defaults.adapter
  const files = [new File(['a'], 'a.xls'), new File(['b'], 'b.xlsx')]
  let body: unknown
  http.defaults.adapter = async config => {
    body = config.data
    return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
  }
  try {
    await compareDongkang('huakang-b', '2026-09', 'CNY', files, new AbortController().signal)
    expect(body).toBeInstanceOf(FormData)
    const data = body as FormData
    expect(data.getAll('files')).toEqual(files)
    expect(['factory_id', 'period', 'currency'].map(field => data.get(field))).toEqual(['huakang-b', '2026-09', 'CNY'])
  } finally {
    http.defaults.adapter = original
  }
})
