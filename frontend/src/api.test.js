// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { fetchMethodology } from './api.js'

afterEach(() => vi.unstubAllGlobals())

it("asks for a method's page in a language with both in the path, as the pages lie on disk", async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: () => ({}) })
  vi.stubGlobal('fetch', fetch)
  await fetchMethodology('el', 'mem')
  expect(fetch.mock.calls[0][0]).toMatch(/\/api\/methodology\/mem\/el$/)
})
