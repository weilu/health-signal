{{> method.overview}}

{{> method.status}}

{{> method.trend}}

{{> method.seasons}}

The community-spread stream is a single designated series per location, not a combination. For COVID-19 it is
location-specific: wastewater in Attica, since there is no Attica test-positivity denominator, and test positivity
nationally.

**What we would like, and what constrains it.** The community-spread stream should track *community transmission*,
distinct from the health-system-load stream. COVID-19 uses wastewater (Attica) and test positivity (national). We
would prefer wastewater for influenza and RSV too, as it is test-independent and would give Attica a local influenza
signal, but the reliability floor (CVₗₙ = 35%, Galani 2022) is validated only for the SARS-CoV-2 assay, and **60–77%
of influenza and RSV detections fall below even that COVID floor**, too noisy to gate a season on. So influenza uses
**sentinel (ILI) positivity** and RSV uses **SARI positivity** (available in both places). Attica influenza cannot
yet flag in-season: sentinel positivity is national-only, and its local substitute, Attica influenza wastewater, is
not yet reliable.

**Open questions for the experts (community-spread stream).**

1. Is SARI positivity an acceptable community proxy for RSV, or is a primary-care (sentinel) RSV measure
   preferable? SARI positivity is itself hospital-based, so RSV's two streams both sit on the severe side, weakening
   the community-versus-severity contrast the two-stream rule depends on.
2. Should Attica influenza be given a locally available community stream (e.g. Attica SARI positivity) so its flag
   can operate, accepting a mixed definition across the two places?
3. *For the wastewater team:* can influenza A/B and RSV get their own validated reliability floors (as SARS-CoV-2
   has), or more sensitive assays, so their wastewater becomes usable as a community stream? That would also give
   Attica influenza the local signal it lacks.

{{> method.waves}}

For COVID-19 the wave-boundary parameters were tuned on the Greek COVID series to separate the real waves (e.g. the
2025 summer and autumn waves) without single-week noise.

{{> method.indicators}}
