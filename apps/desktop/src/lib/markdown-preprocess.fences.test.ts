import { describe, expect, it } from 'vitest'

import { normalizeFilePreviewMath, preprocessMarkdown } from '@/lib/markdown-preprocess'

// Listings whose own text carries fence characters: a ``` mid-line, and the
// inner fences of a markdown example fenced with a longer or other marker.
// Each must reach the renderer byte-for-byte, with the prose after it outside.
const LISTINGS = [
  ['```python', 'def is_fence(line):', '    return line.startswith("```")', 'first = parts[0]', 'cost = "$5"', '```'],
  ['````markdown', '```js', 'const a = arr[0];', '```', '````'],
  ['~~~md', '```sh', 'export A=$5; echo \\(x\\)', '```', '~~~'],
  ['```js', 'const tilde = "~~~ and $5 [1]"', '```']
].map(lines => lines.join('\n'))

describe('fenced code segmentation', () => {
  it('keeps a listing that contains fence characters intact in chat markdown', () => {
    for (const listing of LISTINGS) {
      const output = preprocessMarkdown(`Example:\n\n${listing}\n\nAfter the example.`)

      expect(output).toContain(listing)
      expect(output.endsWith(`${listing}\n\nAfter the example.`)).toBe(true)
    }
  })

  it('keeps the same listings intact in a file preview, CRLF included', () => {
    for (const listing of [...LISTINGS, '```sh\r\nexport A=$5\r\n```']) {
      const input = `Intro \\(y\\)\n\n${listing}\n\nOutro`

      expect(normalizeFilePreviewMath(input)).toBe(`Intro $y$\n\n${listing}\n\nOutro`)
    }
  })

  it('keeps the opening fence of a stream cut inside a second fence, after a closed one', () => {
    const closed = '```python\nprint(1)\n```'
    const cut = '```crow-widget\n{"v":1,"ti'

    expect(preprocessMarkdown(`${closed}\n\nthen\n\n${cut}`)).toContain(cut)
    expect(preprocessMarkdown(cut)).toContain(cut)
  })
})

describe('fenced code scan cost', () => {
  it('scrubs thousands of closed fences followed by an unterminated one in linear time', () => {
    const closed = Array.from({ length: 8000 }, (_, i) => '```js\nconst a' + i + ' = ' + i + '\n```').join('\n\n')
    const text = `${closed}\n\n\`\`\`crow-widget\n{"kind":`
    const t0 = performance.now()
    const out = preprocessMarkdown(text)
    const ms = performance.now() - t0

    expect(out).toContain('```crow-widget\n{"kind":')
    expect(out).toContain('const a7999 = 7999')
    expect(ms).toBeLessThan(1000)
  })
})
