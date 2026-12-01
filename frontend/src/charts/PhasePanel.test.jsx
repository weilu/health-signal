// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { fetchConfig, fetchData, fetchPhases, fetchPhaseStreams, fetchThresholds } from '../api.js'
import { PhasePanel } from './PhasePanel.jsx'

vi.mock('../api.js', () => ({ fetchConfig: vi.fn(), fetchData: vi.fn(), fetchPhases: vi.fn(), fetchPhaseStreams: vi.fn(),
                              fetchThresholds: vi.fn() }))
// The chart draws on a canvas; its props are what the panel decides.
const charted = []
// Each mock chart reports a y-axis width by its label, as a real one reports its fitted axis.
const AXIS = { ILIconsultationrate: 60, SARIrate: 110 }
// The mock joins its group through the real hook, so the panel's grouping is what the test exercises.
vi.mock('./TimeSeriesChart.jsx', async () => {
  const { useEffect } = await import('react')
  const { useAlignedAxis } = await import('./AlignedCharts.jsx')
  return { TimeSeriesChart: (props) => {
    const { axisWidth, onAxisWidth } = useAlignedAxis()
    charted.push({ ...props, axisWidth })
    useEffect(() => { onAxisWidth(AXIS[props.series[0].label] ?? 50) })
    return null
  } }
})
afterEach(() => { cleanup(); vi.resetAllMocks(); charted.length = 0 })

const METHOD = { aedseo: { levels: ['very_low', 'low'], phases: ['in_season', 'out_of_season'],
  active_phases: ['in_season'], stream_roles: ['cases'], trend: true } }
const PHASES = [{ location: 'Greece', pathogen: 'Influenza', period: '2026-W10', method: 'aedseo', phase: 'in_season' }]
const STREAM = { location: 'Greece', pathogen: 'Influenza', method: 'aedseo', role: 'cases', feed: 'clinical',
  series: { indicator: 'ILIconsultationrate' } }

function renderPanel(location = { value: 'Greece' }, range = { from: '2026-W09', to: '2026-W10' }, panel = { id: 'phase', label_key: 'panels.phase' }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PhasePanel panel={panel} target={{ id: 'Influenza', pages: [] }}
          location={location} range={range} latest={range ? '2026-W10' : null} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('PhasePanel', () => {
  it("shades each stream's chart with its levels, as its own tab does", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([
      { location: 'Greece', period: '2026-W10', indicator: 'ILIconsultationrate', value: 57, unit: 'per_100k', dimensions: {} }])
    fetchThresholds.mockResolvedValue([
      { location: 'Greece', indicator: 'ILIconsultationrate', method: 'aedseo', from: '2025-W21', to: '2026-W20', level: 'low',
        lower_bound: 40, dimensions: {} }])
    renderPanel()
    await vi.waitFor(() => expect(charted.some((c) => c.bands?.length)).toBe(true))
    expect(fetchThresholds).toHaveBeenCalledWith(expect.objectContaining({ indicator: 'ILIconsultationrate', method: 'aedseo' }))
    expect(charted.find((c) => c.bands?.length).levels).toEqual(['very_low', 'low'])
  })

  it("draws only the plotted series' bands when the location has another series' thresholds too", async () => {
    // A stream naming fewer dimensions than its feed has can get two series' thresholds; only its own are its bands.
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([{ location: 'Greece', period: '2026-W10', indicator: 'ILIconsultationrate', value: 57,
                                   unit: 'per_100k', dimensions: { survtype: 'primary care sentinel' } }])
    const threshold = (survtype, bound) => ({ location: 'Greece', indicator: 'ILIconsultationrate', method: 'aedseo',
      from: '2025-W21', to: '2026-W20', level: 'low', lower_bound: bound, dimensions: { survtype } })
    fetchThresholds.mockResolvedValue([threshold('primary care sentinel', 40), threshold('primary care syndromic', 99)])
    renderPanel()
    await vi.waitFor(() => expect(charted.some((c) => c.bands?.length)).toBe(true))
    const lows = charted.find((c) => c.bands?.length).bands.filter((b) => b.level === 'low').map((b) => b.lower)
    expect(lows).toEqual([40])
  })


  it("still charts its streams when the pathogen's phase isn't determined yet, and says so", async () => {
    // One stream graded, the other not yet: no pathogen phase, but its evidence is still worth showing.
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue([])
    fetchPhaseStreams.mockResolvedValue([STREAM, { ...STREAM, role: 'admissions', series: { indicator: 'hospitaladmissions' } }])
    fetchData.mockImplementation(({ indicator }) => Promise.resolve([
      { location: 'Greece', period: '2026-W10', indicator, value: 5, unit: 'per_100k', dimensions: {} }]))
    renderPanel(undefined, undefined, { id: 'phase', label_key: 'panels.phase', pattern: 'waves' })
    expect(await screen.findByText('phase.undetermined.waves')).toBeTruthy()
    expect(screen.queryByText('phase.none')).toBeNull()
    // Both streams drawn (a chart may render more than once).
    await vi.waitFor(() => expect(fetchData.mock.calls.map(([q]) => q.indicator).sort()).toEqual(['ILIconsultationrate', 'hospitaladmissions']))
    await vi.waitFor(() => expect(charted.length).toBeGreaterThanOrEqual(2))
  })


  it('waits for the stream lookup instead of showing a stream-less phase', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockReturnValue(new Promise(() => {}))
    renderPanel()
    await screen.findByText('phase.title.season')   // the phases have loaded; only the streams are pending
    expect(screen.getByRole('progressbar')).toBeTruthy()
  })

  it('reports a failed stream lookup', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockRejectedValue(Object.assign(new Error('HTTP 500'), { status: 500 }))
    renderPanel()
    expect(await screen.findByRole('alert')).toBeTruthy()
  })

  it('offers each stream chart as a table', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([
      { location: 'Greece', period: '2026-W09', indicator: 'ILIconsultationrate', value: 41, unit: 'per_100k', dimensions: {} },
      { location: 'Greece', period: '2026-W10', indicator: 'ILIconsultationrate', value: 57, unit: 'per_100k', dimensions: {} }])
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'chart.showTable' }))
    expect(await screen.findByRole('table')).toBeTruthy()
    expect(screen.getByText('57')).toBeTruthy()
  })

  it('says when phases of several locations share the range, with no location filter', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue([...PHASES, { ...PHASES[0], location: 'Attica', phase: 'out_of_season' }])
    fetchPhaseStreams.mockResolvedValue([])
    renderPanel(null)
    expect(await screen.findByText('phase.ambiguous')).toBeTruthy()
    expect(screen.queryByText('assessment.noneInRange')).toBeNull()
  })

  it("charts each stream at its own location, shaded with that location's phase", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue([...PHASES, { ...PHASES[0], location: 'Attica', period: '2026-W09' }])
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([
      { location: 'Greece', period: '2026-W10', indicator: 'ILIconsultationrate', value: 57, unit: 'per_100k', dimensions: {} }])
    renderPanel(null)
    await vi.waitFor(() => expect(charted.length).toBeGreaterThan(0))
    expect(fetchData.mock.calls[0][0].location).toBe('Greece')
    expect([...charted.at(-1).shading]).toEqual(['2026-W10'])   // not Attica's W09
  })

  it('reports why a stream cannot be charted rather than calling it missing', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([
      { location: 'Greece', period: '2026-W09', indicator: 'fluA', value: 4, unit: 'gcL', dimensions: {} },
      { location: 'Greece', period: '2026-W10', indicator: 'fluA', value: 5, unit: 'gcMl', dimensions: {} }])
    renderPanel()
    expect(await screen.findByText('chart.mixedUnits')).toBeTruthy()
  })

  it('gives every stream chart the widest y-axis, so the same week lines up across them', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM, { ...STREAM, role: 'admissions', series: { indicator: 'SARIrate' } }])
    fetchData.mockImplementation(async (params) => [
      { location: 'Greece', period: '2026-W10', indicator: params.indicator, value: 5, unit: 'per_100k', dimensions: {} }])
    renderPanel()
    await vi.waitFor(() => {
      const last = Object.fromEntries(charted.map((p) => [p.series[0].label, p.axisWidth]))
      expect(last).toEqual({ ILIconsultationrate: 110, SARIrate: 110 })
    })
  })

  it('shows a declared phase even with no observation feeds to set the range', async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([])
    renderPanel({ value: 'Greece' }, null)
    expect(await screen.findByText('phase.title.season')).toBeTruthy()
  })


  it("names each stream's location in its heading when there is no location filter", async () => {
    fetchConfig.mockResolvedValue({ methods: METHOD })
    fetchPhases.mockResolvedValue(PHASES)
    fetchPhaseStreams.mockResolvedValue([STREAM])
    fetchData.mockResolvedValue([])
    renderPanel(null)
    expect(await screen.findByRole('heading', { name: 'phase.streamTitle (Greece)' })).toBeTruthy()
  })
})
