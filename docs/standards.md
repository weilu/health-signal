# Dashboard Standards Alignment

The dashboard ([health-signal](https://github.com/weilu/health-signal)) is an open-source, reusable public good, built
to fit existing surveillance standards rather than invent its own.

## Data standards

### ERVISS for respiratory monitoring

The European Respiratory Virus Surveillance Summary, run by ECDC and WHO Europe, is the basis of the built-in `erviss`
profile for clinical respiratory indicators. Its indicators, units and allowed values were verified against publicly
available ERVISS datasets across 30 EU/EEA countries (all 27 EU member states plus Iceland, Liechtenstein and Norway),
and the shared pathogen names use ERVISS spellings (`SARS-CoV-2`, `Influenza`, `RSV`). This lets the dashboard serve a
single country with subnational locations, as in Greece (`greece-public-health`), or be adopted by the EU to display its
member states.

Countries already reporting to ERVISS can feed the dashboard the same data, with no recoding: indicators, dimension
values, age groups and pathogen names are ERVISS's own. The only step is a light mapping of the published file layout,
described below.

**Deviation:** the app reads one domain-agnostic column layout (`location`, `period`, `unit`, …) for every surveillance
domain, so ERVISS's `countryname` and `yearweek` columns are renamed and a `unit` column is added, which ERVISS's files
don't carry. Deployments can also extend the vocabulary with units and values ERVISS doesn't define, such as Greece's
severe acute respiratory infection (SARI) rate per 1,000 admissions, because countries' own surveillance rarely matches
the published one. Extensions can only add, so data valid under ERVISS stays valid.

### PHES-ODM v3.0.1 for wastewater monitoring

The Public Health Environmental Surveillance Open Data Model (CC-BY-4.0) is the basis of the built-in `phes_odm`
profile for wastewater. Its measure, aggregation, fraction, unit and quality codes were checked against the ODM
dictionary. It was chosen because it is the EU's de facto standard, used by the European Commission Joint Research
Centre's EU Sewage Sentinel System and by the Public Health Agency of Canada.

**Deviation:** only the respiratory subset is covered, and rows are weekly, by catchment or region, with an ERVISS
pathogen name, so wastewater lines up and joins with clinical surveillance on location × week × pathogen. Lab metadata
such as limit-of-detection values and protocols stays in ODM's other tables, outside the feed.

## Analytical methods (how Status, Trend and phase are graded)

- **aedseo** (from SSI, Denmark's Statens Serum Institut) is the default method.
  - It grades seasons and waves, and pairs community cases with hospital admissions, following SSI's
    integrated-surveillance guidance (*Begrebsafklaring for integreret overvågning af luftvejsinfektioner*, 2024, in
    Danish).
  - Reference: [aedseo R package](https://cran.r-project.org/package=aedseo) ([source](https://github.com/ssi-dk/aedseo));
    *A method for robust estimation of seasonal onset and intensity in respiratory surveillance data: evaluated using
    data from 21 European countries*, medRxiv 2025, [doi:10.1101/2025.11.18.25340240](https://doi.org/10.1101/2025.11.18.25340240).
- **Moving Epidemic Method (MEM)** is the second method.
  - It is used the way ERVISS uses it for influenza-like illness (ILI) and acute respiratory infection (ARI): epidemic
    and intensity thresholds come from earlier seasons, with levels from baseline to very high and a season window
    starting at week 40 by default.
  - Reference: [mem R package](https://cran.r-project.org/package=mem) (J. E. Lozano); Vega et al. 2013 and 2015,
    *Influenza Other Respir Viruses*.

## Possible but not implemented

Each of these fits the design as new configuration plus a profile, method or connector, without forking the dashboard.

- **IDSR-style thresholds** (Integrated Disease Surveillance and Response): normal / alert / epidemic levels for
  epidemic-prone diseases, as a new method.
- **WHO GLASS** as the vocabulary for an antimicrobial resistance (AMR) profile.
- **WHO AFP surveillance** for a polio profile.
- **HIV 95-95-95** targets, as a way of grading against fixed targets.
- **DHIS2 connector**, for countries that use DHIS2 as their health management information system.

## Software and open-source conventions

- **OpenAPI**: the gated JSON API publishes `/docs`, `/redoc` and `/openapi.json`, which serve as the baseline way for
  AI agents to access it.
- **SemVer**: the feed contract carries a semantic-versioned `schema_version`. An extended profile reports its
  version as `<base>+<name>`.
- **World Bank Group open-source catalog requirements**: the repo has the MIT License plus the World Bank IGO Rider,
  a `CITATION.cff`, a Contributor Covenant code of conduct and a `CONTRIBUTING.md`.

Overall, it follows European respiratory surveillance practice for data (ERVISS for clinical data, PHES-ODM for
wastewater) and grading (aedseo and MEM). Other domains can plug in later through their own WHO standards as new
profiles, without forking the dashboard.
