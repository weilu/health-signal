import 'katex/dist/katex.min.css'
import { Children, isValidElement, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Box, Link, Paper, SvgIcon, Tooltip, Typography } from '@mui/material'
import { alpha } from '@mui/material/styles'
import { useTranslation } from 'react-i18next'
import { Link as RouterLink, useLocation } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import rehypeSlug from 'rehype-slug'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import { fetchMethodology } from '../api.js'
import { useMethod } from '../useMethod.js'
import { inSentence } from '../labels.js'
import { Block } from '../methodology/blocks.jsx'
import { ResourceBoundary } from '../ResourceBoundary.jsx'

const textOf = (children) => Children.toArray(children)
  .map((c) => (typeof c === 'string' ? c : isValidElement(c) ? textOf(c.props.children) : '')).join('')

// A value as the served grades were made with it. Where the settings now say another (`<used>|<configured>`, until
// the dashboard is regraded), a warning says so on hover.
function Setting({ value }) {
  const { t } = useTranslation()
  const [used, configured] = value.split('|')
  // A label (a level, a feed) sits mid-sentence, so it loses its capital unless that starts an acronym. A feed or
  // quality the deployment gives no label is named by its id, as elsewhere on the dashboard.
  const text = (v) => v.split(', ').map((part) => (part.startsWith('t:')
    ? inSentence(t(part.slice(2), { defaultValue: part.split('.').at(-1) })) : part)).join(', ')
  const changed = configured !== undefined && t('methodology.settingChanged', { used: text(used), configured: text(configured) })
  return (
    <Box component="span" data-setting sx={(theme) => ({ px: 0.25, bgcolor: alpha(theme.palette.warning.main, 0.1),
                                                         borderBottom: '1px dotted', borderColor: 'warning.main' })}>
      {text(used)}
      {changed && (
        <Tooltip title={changed}>
          <Box component="span" tabIndex={0} sx={{ display: 'inline-flex', verticalAlign: 'text-top', ml: 0.25 }}>
            <SvgIcon titleAccess={changed} sx={{ fontSize: '1em', color: 'warning.dark' }}>
              <path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z" />
            </SvgIcon>
          </Box>
        </Tooltip>
      )}
    </Box>
  )
}

// rehype-slug gives each heading its anchor: Unicode-aware, so Greek headings get one too, and a repeated heading
// gets its own (notes, notes-1).
function Heading({ as, id, children }) {
  return <Typography variant={as === 'h2' ? 'h5' : 'h6'} component={as} id={id}
    sx={{ mt: 4, mb: 1, scrollMarginTop: 16 }}>{children}</Typography>
}

// The contents list reads the rendered ## and ### headings, so its text and anchors are the headings' own (links,
// emphasis and code included), and a heading-like line in a code block is never one.
function Article({ page, onHeadings }) {
  const article = useRef(null)
  useEffect(() => {
    onHeadings([...article.current.querySelectorAll('h2, h3')]
      .map((el) => ({ level: el.tagName === 'H3' ? 3 : 2, text: el.textContent, id: el.id })))
  }, [page, onHeadings])
  const components = {
    h2: ({ id, children }) => <Heading as="h2" id={id}>{children}</Heading>,
    h3: ({ id, children }) => <Heading as="h3" id={id}>{children}</Heading>,
    // Settings arrive as inline code `hs:<value>`; anything else stays code.
    code: ({ className, children }) => {
      const text = textOf(children)
      return !className && text.startsWith('hs:') ? <Setting value={text.slice(3)} /> : <code className={className}>{children}</code>
    },
    // A generated block arrives as a fenced `hs-block` naming it.
    pre: ({ children }) => {
      const code = Children.only(children)
      return code.props.className === 'language-hs-block'
        ? <Block name={textOf(code.props.children).trim()} blocks={page.blocks} />
        : <pre>{children}</pre>
    },
  }
  return (
    <Box ref={article} sx={{ '& table': { borderCollapse: 'collapse', my: 2 }, '& th, & td': { textAlign: 'left', px: 1, py: 0.5,
                                                                                   borderBottom: 1, borderColor: 'divider' } }}>
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeSlug, rehypeKatex]} components={components}>
        {page.markdown}
      </ReactMarkdown>
    </Box>
  )
}

function Contents({ items }) {
  const { t } = useTranslation()
  const { search } = useLocation()
  const [current, setCurrent] = useState(null)
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return undefined
    const observer = new IntersectionObserver((entries) => {
      const seen = entries.filter((e) => e.isIntersecting).map((e) => e.target.id)
      if (seen.length) setCurrent(seen[0])
    }, { rootMargin: '0px 0px -70% 0px' })
    items.forEach((h) => { const el = document.getElementById(h.id); if (el) observer.observe(el) })
    return () => observer.disconnect()
  }, [items])
  return (
    <Box component="nav" aria-label={t('methodology.contents')}
      sx={{ position: { md: 'sticky' }, top: 16, alignSelf: 'start', pr: 2, borderRight: { md: 1 }, borderColor: 'divider' }}>
      {items.map((h) => (
        // A router link keeps the page's own path: the served page has a <base href>, against which a bare
        // "#section" would leave the page. It keeps the header's filters too. The router doesn't scroll to a hash,
        // so the click does.
        <Link key={h.id} component={RouterLink} to={{ search, hash: h.id }} replace underline="hover"
          onClick={() => document.getElementById(h.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
          aria-current={current === h.id ? 'location' : undefined}
          sx={{ display: 'block', pl: h.level === 3 ? 2 : 0, py: 0.5, fontSize: '0.875rem',
                color: current === h.id ? 'text.primary' : 'text.secondary',
                fontWeight: current === h.id ? 600 : 400 }}>
          {h.text}
        </Link>
      ))}
    </Box>
  )
}

export default function MethodologyPage() {
  const { t, i18n } = useTranslation()
  const method = useMethod()?.name
  // The selected method's page, once the config says which that is.
  const query = useQuery({ queryKey: ['methodology', i18n.language, method], queryFn: () => fetchMethodology(i18n.language, method),
                           enabled: !!method })
  const [items, setItems] = useState([])
  return (
    <ResourceBoundary query={query}>
      {(page) => (
        <Paper variant="outlined" sx={{ p: { xs: 2, md: 3 } }}>
          <Typography variant="h4" component="h1" sx={{ mb: 2 }}>{t('nav.methodology')}</Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '220px minmax(0, 1fr)' }, gap: 4 }}>
            <Contents items={items} />
            <Article page={page} onHeadings={setItems} />
          </Box>
        </Paper>
      )}
    </ResourceBoundary>
  )
}
