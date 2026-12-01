// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { fetchAssessments, fetchConfig, fetchData, fetchThresholds } from '../api.js'
import { TimeSeriesPanel } from './TimeSeriesPanel.jsx'

// The chart draws on a canvas; its props are what the panel decides.
const charted = []
vi.mock('./TimeSeriesChart.jsx', () => ({ TimeSeriesChart: (props) => { charted.push(props); return null },
                                          useChartPalette: () => ['#000', '#111', '#222'] }))

vi.mock('../api.js', () => ({ fetchAssessments: vi.fn(), fetchConfig: vi.fn(), fetchData: vi.fn(), fetchThresholds: vi.fn() }))
afterEach(() => { cleanup(); vi.resetAllMocks(); charted.length = 0 })

const METHOD = { aedseo: { levels: ['very_low', 'low'], phases: ['in_season', 'out_of_season'], active_phases: ['in_season'],
  stream_roles: [], trend: true } }
const GREECE_W10 = { location: 'Greece', period: '2026-W10', indicator: 'fluA', value: 5, unit: 'gcL', dimensions: {} }
const PANEL = { id: 'load', type: 'timeseries', label_key: 'panels.load', query: { feed: 'wastewater', indicator: 'fluA', dimensions: {} } }

function renderPanel(location = { value: 'Attica' }, panel = PANEL, entry = '/influenza/ww') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/login" element={<p>login page</p>} />
          <Route path="*" element={<TimeSeriesPanel panel={panel} target={{ id: "Influenza", label_key: "targets.Influenza" }} location={location}
            range={{ from: '2026-W01', to: '2026-W20' }} latest="2026-W20" />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('TimeSeriesPanel assessments', () => {
  it('says the status is unavailable when the assessment lookup fails', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([])
    fetchThresholds.mockResolvedValue([])
    fetchAssessments.mockRejectedValue(Object.assign(new Error('HTTP 500'), { status: 500 }))
    renderPanel()
    expect(await screen.findByText('assessment.unavailable')).toBeTruthy()
  })

  it('sends an expired session from a threshold lookup to login', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([])
    fetchAssessments.mockResolvedValue([])
    fetchThresholds.mockRejectedValue(Object.assign(new Error('HTTP 401'), { status: 401 }))
    renderPanel()
    expect(await screen.findByText('login page')).toBeTruthy()
  })

  it("uses only the plotted series' rows for tiles and bands", async () => {
    // No location filter: Greece is plotted, but the lookups also hold Attica.
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([GREECE_W10])
    fetchAssessments.mockResolvedValue([{ location: 'Greece', period: '2026-W10', level: 'low', phase: 'in_season', method: 'aedseo' },
                                        { location: 'Attica', period: '2026-W09', level: 'high', phase: 'in_season', method: 'aedseo' }])
    fetchThresholds.mockResolvedValue([{ location: 'Attica', dimensions: {}, from: '2025-W21', to: '2026-W20', level: 'low', lower_bound: 1 }])
    renderPanel(null)
    expect(await screen.findByText('level.low')).toBeTruthy()
    expect(screen.queryByText('level.high')).toBeNull()
    const props = charted.at(-1)
    expect(props.bands ?? []).toEqual([])
  })

  it("shades no season or wave on an indicator's chart, which the overview's Key signals show", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([GREECE_W10])
    fetchAssessments.mockResolvedValue([{ location: 'Greece', period: '2026-W10', level: 'low', phase: 'in_season', method: 'aedseo' }])
    fetchThresholds.mockResolvedValue([])
    renderPanel(null)
    expect(await screen.findByText('level.low')).toBeTruthy()
    expect(charted.at(-1).shading ?? null).toBeNull()
  })

  it("shows no other population's status or bands on a chart", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([GREECE_W10])
    fetchAssessments.mockResolvedValue([{ location: 'Attica', period: '2026-W10', level: 'high', method: 'aedseo' }])
    fetchThresholds.mockResolvedValue([{ location: 'Attica', dimensions: {}, from: '2025-W21', to: '2026-W20', level: 'low', lower_bound: 1 }])
    renderPanel(null)
    await vi.waitFor(() => expect(charted.length).toBeGreaterThan(0))
    expect(screen.queryByText('level.high')).toBeNull()
    expect(charted.at(-1).bands ?? []).toEqual([])
  })

  it('draws threshold bands for a series with no assessment history', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([GREECE_W10])
    fetchAssessments.mockResolvedValue([])
    fetchThresholds.mockResolvedValue([{ location: 'Greece', dimensions: {}, from: '2025-W21', to: '2026-W20', level: 'low', lower_bound: 1 }])
    renderPanel({ value: 'Greece' })
    await vi.waitFor(() => expect((charted.at(-1)?.bands ?? []).length).toBeGreaterThan(0))
  })


  it('shows no tile or overlay when its own data mixes series', async () => {
    // W09 has no fraction, W10 has fraction=liq: the chart reports a mix, so no one series' status applies.
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([{ ...GREECE_W10, period: '2026-W09' }, { ...GREECE_W10, dimensions: { fraction: 'liq' } }])
    fetchAssessments.mockResolvedValue([{ location: 'Greece', period: '2026-W09', level: 'low', phase: 'in_season', method: 'aedseo', dimensions: {} }])
    fetchThresholds.mockResolvedValue([{ location: 'Greece', dimensions: {}, from: '2025-W21', to: '2026-W20', level: 'low', lower_bound: 1 }])
    renderPanel({ value: 'Greece' })
    await screen.findByText('chart.mixedSeries')
    // Let the assessment lookups land: a tile would appear only after them.
    await vi.waitFor(() => expect(fetchAssessments).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(screen.queryByText('level.low')).toBeNull()
  })
})

describe('TimeSeriesPanel under a method that does not grade it', () => {
  it("says so instead of showing another method's grade, and draws no bands", async () => {
    fetchConfig.mockResolvedValue({ methods: { ...METHOD, mem: { levels: ['baseline', 'low'], phases: [], active_phases: [] } } })
    fetchData.mockResolvedValue([GREECE_W10])
    renderPanel({ value: 'Greece' }, { ...PANEL, methods: ['aedseo'] }, '/influenza/ww?method=mem')
    expect(await screen.findByText('assessment.notGradedWith')).toBeTruthy()
    expect(fetchAssessments).not.toHaveBeenCalled()
    expect(charted.every((c) => !c.bands)).toBe(true)
  })
})

describe('TimeSeriesPanel lines a reader can turn on and off', () => {
  const SPLIT = { id: 'by_age', type: 'timeseries', label_key: 'panels.by_age', series_by: 'age', series_shown: ['80+'],
                  query: { feed: 'clinical', indicator: 'vaccinedoses', dimensions: {} } }
  const row = (age, value) => ({ location: 'Greece', period: '2026-W10', indicator: 'vaccinedoses', value, unit: 'count',
                                 dimensions: { age } })

  it('starts with the configured lines, and toggles the others', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([row('18-24', 5), row('80+', 9)])
    renderPanel({ value: 'Greece' }, SPLIT)
    const chips = await screen.findAllByRole('button', { pressed: false })
    expect(chips).toHaveLength(1)
    expect(screen.getAllByRole('button', { pressed: true })).toHaveLength(1)
    expect([...charted.at(-1).hidden]).toEqual(['18-24'])
    fireEvent.click(chips[0])
    await vi.waitFor(() => expect([...charted.at(-1).hidden]).toEqual([]))
  })

  it("keeps the configured default for a line that appears after the reader's first click", async () => {
    // Only the reader's own choices are remembered: a line new to a wider range starts as series_shown says.
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockImplementation(async (params) => (params.week_from === '2026-W01'
      ? [row('18-24', 5), row('80+', 9)] : [row('18-24', 5), row('25-49', 7), row('80+', 9)]))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = (range) => (
      <QueryClientProvider client={client}>
        <MemoryRouter><TimeSeriesPanel panel={SPLIT} target={{ id: 'SARS-CoV-2', label_key: 'targets.SARS-CoV-2' }}
          location={{ value: 'Greece' }} range={range} latest="2026-W20" /></MemoryRouter>
      </QueryClientProvider>)
    const { rerender } = render(view({ from: '2026-W01', to: '2026-W20' }))
    fireEvent.click(await screen.findByRole('button', { pressed: false }))   // 18-24 on
    await vi.waitFor(() => expect([...charted.at(-1).hidden]).toEqual([]))
    rerender(view({ from: '2025-W01', to: '2026-W20' }))
    await vi.waitFor(() => expect([...charted.at(-1).hidden]).toEqual(['25-49']))
  })

  it('keeps a split chart with one line in range on its toggles, so a line set off stays off', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([row('18-24', 5)])
    renderPanel({ value: 'Greece' }, SPLIT)
    expect(await screen.findByRole('button', { pressed: false })).toBeTruthy()
    expect([...charted.at(-1).hidden]).toEqual(['18-24'])
  })
})

describe('TimeSeriesPanel sites', () => {
  const SITED = { ...PANEL, site_by: 'site' }
  const row = (site, value) => ({ location: 'Thessaly', period: '2026-W10', indicator: 'fluA', value, unit: 'gcL', dimensions: { site } })

  it('draws one line per site where the location has several, with no tiles', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([row('Larissa', 5), row('Volos', 7)])
    fetchAssessments.mockResolvedValue([{ ...row('Larissa'), level: 'low', method: 'aedseo' }, { ...row('Volos'), level: 'low', method: 'aedseo' }])
    fetchThresholds.mockResolvedValue([])
    renderPanel({ value: 'Thessaly' }, SITED)
    await vi.waitFor(() => expect(charted.at(-1)?.series.map((s) => s.label)).toEqual(['Larissa', 'Volos']))
    expect(screen.queryByText('level.low')).toBeNull()
    expect(screen.queryByText('assessment.ambiguous')).toBeNull()
  })

  it('gives each site a toggle', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([row('Larissa', 5), row('Volos', 7)])
    fetchAssessments.mockResolvedValue([])
    fetchThresholds.mockResolvedValue([])
    renderPanel({ value: 'Thessaly' }, SITED)
    expect(await screen.findAllByRole('button', { pressed: true })).toHaveLength(2)
  })

  it("keeps a single site's tiles", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchData.mockResolvedValue([row('Larissa', 5)])
    fetchAssessments.mockResolvedValue([{ ...row('Larissa'), level: 'low', method: 'aedseo' }])
    fetchThresholds.mockResolvedValue([])
    renderPanel({ value: 'Thessaly' }, SITED)
    expect(await screen.findByText('level.low')).toBeTruthy()
  })
})
