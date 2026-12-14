import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const popupStyles = readFileSync(resolve('apps/extension/src/popup/styles.css'), 'utf8');

function declarationsFor(selector: string): string {
  const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/gu, '\\$&');
  const match = popupStyles.match(new RegExp(`${escapedSelector}\\s*\\{([^}]*)\\}`, 'u'));
  expect(match, `Missing CSS rule for ${selector}`).not.toBeNull();
  return match?.[1].replace(/\s+/gu, ' ').trim() ?? '';
}

function dimension(rule: string, property: 'height' | 'width') {
  const value = rule.split(';').map(item => item.trim()).find(item => item.startsWith(property + ':'));
  const size = value?.slice(property.length + 1).trim();
  expect(size).toBeTruthy();
  expect(size).not.toMatch(/^0(?:[a-z%]+)?$/iu);
  return size;
}

describe('popup browser style parity', () => {
  it('neutralizes Firefox native range styling behind the custom thinking slider', () => {
    const track = declarationsFor('.thinking-slider::-moz-range-track');
    const webkitTrack = declarationsFor('.thinking-slider::-webkit-slider-runnable-track');
    expect(dimension(track, 'height')).toBe(dimension(webkitTrack, 'height'));
    expect(track).toContain('border: 0');
    expect(track).toContain('background: transparent');

    const progress = declarationsFor('.thinking-slider::-moz-range-progress');
    expect(dimension(progress, 'height')).toBe(dimension(track, 'height'));
    expect(progress).toContain('border: 0');
    expect(progress).toContain('background: transparent');

    const thumb = declarationsFor('.thinking-slider::-moz-range-thumb');
    const webkitThumb = declarationsFor('.thinking-slider::-webkit-slider-thumb');
    expect(dimension(thumb, 'width')).toBe(dimension(webkitThumb, 'width'));
    expect(dimension(thumb, 'height')).toBe(dimension(webkitThumb, 'height'));
    expect(thumb).toContain('border: 0');
    expect(thumb).toContain('background: transparent');
    expect(thumb).toContain('opacity: 0');
  });
});
