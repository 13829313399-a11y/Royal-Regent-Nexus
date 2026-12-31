// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { strToU8, unzipSync, zipSync } from 'fflate'
import { describe, expect, it } from 'vitest'
import { readStageWorkbook } from '../../../../scripts/qa-stage-workbook'

describe.each(['01', '02'] as const)('WPS 阶段转换 %s', format => {
  it('preserves edited workbook parts and updates the cover on each round trip', () => {
    const folder = resolve('src/features/qa-engineering-tests/ep', format === '02' ? '02' : '')
    const template = unzipSync(readFileSync(resolve(folder, format === '02' ? '02.xlsx' : 'silverlit-ep.xlsx')))
    const variants = unzipSync(readFileSync(resolve(folder, 'checkbox-variants.zip')))
    const original: typeof template = { ...template, 'customXml/item1.xml': strToU8('<notes>WPS 修改记录</notes>') }
    const source = zipSync(original)
    for (const stage of ['FEP', 'PP'] as const) {
      const report = readStageWorkbook(source, window)
      expect([report.format, report.stage]).toEqual([format, 'EP'])
      const target = report.copy(stage, template, variants)
      const parts = unzipSync(target)
      expect(Object.keys(parts)).toEqual(Object.keys(original))
      const changed = Object.keys(parts).filter(k => Buffer.compare(parts[k]!, original[k]!) !== 0)
      const control = stage === 'FEP' ? 2 : 3
      expect(changed.sort()).toEqual([1, control].flatMap(i => [
        'xl/jdecontrols/jdecontrol' + i + '.xml', 'xl/media/image' + i + '.png',
      ]).sort())
      const saved = readStageWorkbook(target, window)
      expect(saved.stage).toBe(stage)
      expect(readStageWorkbook(saved.copy('EP', template, variants), window).stage).toBe('EP')
    }
  }, 30000)
})
