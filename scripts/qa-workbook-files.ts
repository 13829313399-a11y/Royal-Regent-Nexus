import { lstat, readFile, stat } from 'node:fs/promises'
import { join } from 'node:path'
import type { WorkbookFile } from '../src/features/qa-engineering-tests/types'

export const workbookIdPattern = /^\d{8}-\d{6}-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const errno = (error: unknown) => (error as NodeJS.ErrnoException)?.code

export async function workingPath(root: string, id: string) {
  if (!workbookIdPattern.test(id)) throw new Error('工作簿编号无效。')
  let relative = 'EP全面测试报告-' + id + '.xlsx'
  try { relative = (await readFile(join(root, '.ep-index', id + '.txt'), 'utf8')).replaceAll('\\', '/') }
  catch (e) { if (errno(e) !== 'ENOENT') throw e }
  if (!/^(?:[0-9]{4}年\/(?:0[1-9]|1[0-2])月\/(?:EP|FEP|PP|盐雾|水溶模胶纸老化跌落|部门申请表)\/)?[^/\\:*?"<>|\x00-\x1f]+\.xlsx$/i.test(relative))
    throw new Error('工作簿文件路径无效。')
  let path = root
  for (const part of relative.split('/')) {
    path = join(path, part)
    try { if ((await lstat(path)).isSymbolicLink()) throw new Error('工作簿文件路径无效。') }
    catch (e) { if (errno(e) !== 'ENOENT') throw e }
  }
  return path
}

/** Read the current working file on demand. Cache only its cover and content digest. */
export class WorkbookFiles {
  private cache = new Map<string, { signature: string; value: Promise<WorkbookFile> }>()
  constructor(private root: string, private readCover: (path: string) => Promise<WorkbookFile>) {}

  async get(id: string): Promise<WorkbookFile> {
    const path = await workingPath(this.root, id)
    const file = await stat(path, { bigint: true })
    if (!file.isFile() || file.size > 64n * 1024n * 1024n) throw new Error('工作簿无法读取或超过 64 MB。')
    const signature = [path, file.ino, file.size, file.ctimeNs, file.mtimeNs].join(':')
    const cached = this.cache.get(id)
    if (cached?.signature === signature) return cached.value
    const value = this.readCover(path)
    const item = { signature, value }
    this.cache.set(id, item)
    try { return await value }
    catch (error) {
      if (this.cache.get(id) === item) this.cache.delete(id)
      throw error
    }
  }
}
