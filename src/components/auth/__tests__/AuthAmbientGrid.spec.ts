import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AuthAmbientGrid from '../AuthAmbientGrid.vue'

const source = readFileSync(
  join(process.cwd(), 'src/components/auth/AuthAmbientGrid.vue'),
  'utf8',
)

describe('AuthAmbientGrid', () => {
  it.each(['login', 'register'] as const)('keeps the %s decoration out of the tab order', variant => {
    const wrapper = mount(AuthAmbientGrid, { props: { variant } })
    const root = wrapper.get('.auth-ambient-grid')
    const cells = wrapper.findAll('.auth-ambient-grid__cell')

    expect(root.attributes('aria-hidden')).toBe('true')
    expect(root.attributes('data-variant')).toBe(variant)
    expect(Number(root.attributes('data-candidate-count'))).toBe(cells.length)
    expect(cells.length).toBeGreaterThan(0)
    expect(wrapper.find('a, button, input, select, textarea, [tabindex]').exists()).toBe(false)
    expect(cells.every((cell) => cell.attributes('aria-hidden') === 'true')).toBe(true)
  })

  it('renders deterministic decoration without a script-driven animation loop', () => {
    for (const variant of ['login', 'register'] as const) {
      const firstRender = mount(AuthAmbientGrid, { props: { variant } })
      const secondRender = mount(AuthAmbientGrid, { props: { variant } })
      const firstStyles = firstRender.findAll('.auth-ambient-grid__cell').map((cell) => cell.attributes('style'))
      const secondStyles = secondRender.findAll('.auth-ambient-grid__cell').map((cell) => cell.attributes('style'))

      expect(firstStyles).toEqual(secondStyles)
      expect(new Set(firstStyles).size).toBe(firstStyles.length)
    }

    expect(source).not.toContain('Math.random')
    expect(source).not.toContain('setInterval')
    expect(source).not.toContain('requestAnimationFrame')
    expect(source).not.toMatch(/<canvas\b/i)
    expect(source).not.toMatch(/mouse(move|enter|leave)|pointer(move|enter|leave)/i)
  })
})
