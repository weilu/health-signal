import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Navigate } from 'react-router-dom'
import { Alert, Button, Paper, Stack, Typography } from '@mui/material'
import { alpha } from '@mui/material/styles'
import { useTranslation } from 'react-i18next'
import { fetchAssessments, fetchData, fetchThresholds } from '../api.js'
import { bandsFor, bySite, combinedState, ofSeries, pickInRange, plottedSeries, singleSeries } from '../assessments.js'
import { useMethod } from '../useMethod.js'
import { StatusTrendTiles, TileGrid, TileMessage } from './StatusTrendTiles.jsx'
import { ResourceBoundary } from '../ResourceBoundary.jsx'
import { toChartModel } from '../series.js'
import { chartSubtitle, chartTitle, panelLabel, seriesLabel, weekStamp } from '../labels.js'
import { panelParams } from '../filters.js'
import { SeriesTable } from './SeriesTable.jsx'
import { TimeSeriesChart, useChartPalette } from './TimeSeriesChart.jsx'
import { SeriesToggles } from './SeriesToggles.jsx'

export function TimeSeriesPanel({ panel, target, location, range, latest }) {
  const { t } = useTranslation()
  const palette = useChartPalette()
  const method = useMethod()
  const [asTable, setAsTable] = useState(false)
  // Lines the reader turned on or off; until then, the config's first choice (all, or series_shown).
  const [toggled, setToggled] = useState(null)
  const params = panelParams(panel.query, location?.value, range)
  const query = useQuery({ queryKey: ['data', params], queryFn: () => fetchData(params) })
  // A location with several sites draws one line each, as if split by the site.
  const splitBy = panel.series_by ?? (bySite(query.data, panel.site_by) ? panel.site_by : null)
  // Tiles describe one series, so panels split into several lines get none; nor does a panel the selected method
  // doesn't grade, which says so rather than show another method's grade.
  const graded = !panel.methods || panel.methods.includes(method?.name)
  const single = !splitBy && !!method && graded
  // Over the whole history, so the range only re-picks a row; the summary builds the same key and shares the cache.
  const aParams = { ...panelParams(panel.query, location?.value), method: method?.name }
  const assessed = useQuery({ queryKey: ['assessments', aParams], queryFn: () => fetchAssessments(aParams), enabled: single })
  const tParams = { ...params, method: method?.name }
  const thresholds = useQuery({ queryKey: ['thresholds', tParams], queryFn: () => fetchThresholds(tParams), enabled: single })
  // Without a location filter the lookups can hold other populations than the one plotted (e.g. Attica's
  // history beside Greece's chart): keep only the plotted series' rows for tiles and bands.
  const plotted = plottedSeries(query.data)
  const own = (rows) => (plotted?.mixed ? [] : plotted ? (rows ?? []).filter((r) => ofSeries(r, plotted)) : rows ?? [])
  const assessedRows = own(assessed.data)
  const thresholdRows = own(thresholds.data)
  const pick = single && range && assessed.data && assessedRows.length ? pickInRange(assessedRows, range, latest) : null
  // Cached rows keep serving through a failed refetch; only a lookup that never loaded counts as failed.
  const lookups = single ? combinedState([assessed, thresholds]) : 'ok'
  // Bands need no assessment history, but may not merge several series. Seasons and waves are shaded only on the
  // overview's Key signals, which show the pathogen's phase rather than one indicator's.
  const overlays = single && !pick?.ambiguous && singleSeries([...assessedRows, ...thresholdRows])
  const chartExtras = overlays ? { bands: bandsFor(thresholdRows, method.levels), levels: method.levels } : {}
  const title = panelLabel(t, panel)
  const heading = chartTitle(t, panel, target, location)
  const subtitle = chartSubtitle(t, panel, target, location)
  const card = (
    <Paper component="section" variant="outlined" aria-label={heading} sx={{ p: 2, minWidth: 0 }}>
      <Stack direction="row" spacing={2} sx={{ alignItems: 'flex-start', justifyContent: 'space-between', mb: 1 }}>
        <div>
          <Typography variant="h6" component="h2">{heading}</Typography>
          {subtitle && (
            <Typography variant="body2" sx={{ fontStyle: 'italic', color: (theme) => alpha(theme.palette.text.secondary, 0.85) }}>
              {subtitle}
            </Typography>
          )}
        </div>
        <Button size="small" sx={{ flexShrink: 0 }} onClick={() => setAsTable((v) => !v)}>
          {t(asTable ? 'chart.showChart' : 'chart.showTable')}
        </Button>
      </Stack>
      <ResourceBoundary query={query}>
        {(rows) => {
          const model = toChartModel(rows, splitBy, palette.length, range)
          if (model.status !== 'ok') {
            const span = range && { from: weekStamp(t, range.from), to: weekStamp(t, range.to) }
            const message = model.status !== 'empty' || !span ? t(`chart.${model.status}`, model)
              : location ? t('chart.emptyAt', { location: location.label, ...span }) : t('chart.emptyIn', span)
            return <Alert severity={model.status === 'empty' ? 'info' : 'warning'}>{message}</Alert>
          }
          const series = model.series.map((s) => ({ ...s, label: splitBy ? seriesLabel(t, splitBy, s.key) : title }))
          const unit = t(`unit.${model.unit}`, { defaultValue: model.unit })
          if (asTable) return <SeriesTable periods={model.periods} series={series} unit={unit} />
          // A split chart keeps its toggles even with one line in range, so a line set off stays off; so do a
          // location's several sites.
          if (!splitBy) return <TimeSeriesChart periods={model.periods} series={series} unit={unit} scale={panel.y_scale} {...chartExtras} />
          const hidden = toggled ?? new Set(panel.series_shown ? series.map((s) => s.key).filter((k) => !panel.series_shown.includes(k)) : [])
          const toggle = (key) => setToggled(new Set(hidden.has(key) ? [...hidden].filter((k) => k !== key) : [...hidden, key]))
          return (
            <>
              <SeriesToggles series={series} colours={palette} hidden={hidden} onToggle={toggle} />
              <TimeSeriesChart periods={model.periods} series={series} unit={unit} scale={panel.y_scale} hidden={hidden} {...chartExtras} />
            </>
          )
        }}
      </ResourceBoundary>
    </Paper>
  )
  if (lookups === 'unauth') return <Navigate to="/login" replace />
  // A failed lookup must not read as "never assessed"; an ambiguous one leaves the chart's own warning to explain.
  const methodName = method && t(`methods.${method.name}.name`, { defaultValue: method.name })
  const tiles = !splitBy && method && !graded ? <TileMessage text={t('assessment.notGradedWith', { method: methodName })} />
    : lookups === 'error' ? <Alert severity="warning">{t('assessment.unavailable')}</Alert>
    : pick?.ambiguous ? <Alert severity="info">{t('assessment.ambiguous')}</Alert>
    : pick && <StatusTrendTiles pick={pick} method={method} />
  return <TileGrid card={card} tiles={tiles} />
}
