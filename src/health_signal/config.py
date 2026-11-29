import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (BaseModel, ConfigDict, Field, PositiveInt, PrivateAttr, computed_field,
                      field_validator, model_validator)

from .methods import METHODS
from .profile import PATHOGENS, PROFILES, DenominatorRule, Profile, implies_message


class Branding(BaseModel):
    logo: str | None = None
    favicon: str | None = None
    theme: dict = Field(default_factory=dict)


class SiteConfig(BaseModel):
    # App/OpenAPI name only; user-facing text comes from the locale files via i18n keys.
    title: str
    default_locale: str = "en"
    locales: list[str] = Field(default_factory=lambda: ["en"])
    # Path prefixes that bypass auth. Default empty = everything is locked (opt-in public).
    public_paths: list[str] = Field(default_factory=list)
    # Server-only: the deployment's own UI text, <language>.json per offered language (spec §9).
    locales_dir: Path | None = None
    # Server-only: the deployment's methodology page, <language>.md per offered language (spec §9).
    methodology_dir: Path | None = None
    # Server-only: pages the deployment writes itself (Page.embed), served under /embeds behind the sign-in.
    embeds_dir: Path | None = None

    def embed_file(self, embed: str) -> Path | None:
        """The file an embed names, or None when it isn't a file inside embeds_dir."""
        if self.embeds_dir is None:
            return None
        # Normalised, not resolved: ".." can't climb out, but a link the deployment put inside is followed.
        root = Path(os.path.abspath(self.embeds_dir))
        path = Path(os.path.abspath(root / embed))
        return path if path.is_relative_to(root) and path.is_file() else None

    @field_validator("public_paths")
    @classmethod
    def _normalize_public_paths(cls, paths: list[str]) -> list[str]:
        # Only a literal "/" may match all: "", "//" or whitespace would also normalize to "/" and
        # silently make the whole site public.
        normalized = []
        for p in paths:
            if p != "/" and not p.strip("/").strip():
                raise ValueError(f'{p!r} is not a valid path prefix; use "/" (exactly) for the whole site')
            normalized.append("/" + p.strip("/"))
        return normalized

    def opens(self, path: str) -> bool:
        # By prefix at a path boundary ("/" = whole site).
        return any(prefix == "/" or path == prefix or path.startswith(prefix + "/") for prefix in self.public_paths)

    @model_validator(mode="after")
    def _default_locale_is_offered(self) -> "SiteConfig":
        # fallbackLng is default_locale; one outside the configured locales renders raw keys.
        if self.default_locale not in self.locales:
            raise ValueError(
                f"default_locale {self.default_locale!r} must be one of the configured locales {self.locales}"
            )
        return self


class PanelQuery(BaseModel):
    # `dimensions` is a map so other profiles (e.g. wastewater) need no new fields. Location and dates
    # are dashboard filters, not panel settings.
    model_config = ConfigDict(extra="forbid")  # a misspelt key would otherwise be silently dropped
    feed: str  # no default: every panel says which feed it reads
    indicator: str
    dimensions: dict[str, str] = Field(default_factory=dict)


class Panel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    type: Literal["timeseries", "phase", "summary"] = "timeseries"  # phase and summary build the Overview
    query: PanelQuery | None = None
    series_by: str | None = None  # one line per value of this dimension
    # The lines shown at first, by series_by value; readers turn the others on. None = every line.
    series_shown: list[str] | None = None
    # Log for values spanning orders of magnitude (wastewater loads), where linear flattens all but the peaks.
    y_scale: Literal["linear", "log"] = "linear"

    @model_validator(mode="after")
    def _fields_fit_the_kind(self) -> "Panel":
        # phase and summary work from their target and the location filter, not a query.
        if self.type == "timeseries" and self.query is None:
            raise ValueError(f"panel {self.id!r}: a timeseries panel needs a query")
        if self.type != "timeseries" and (self.query is not None or self.series_by is not None
                                          or self.y_scale != "linear"):
            raise ValueError(f"panel {self.id!r}: a {self.type} panel takes no query, series_by or y_scale")
        if self.series_shown is not None and self.series_by is None:
            raise ValueError(f"panel {self.id!r}: series_shown picks among series_by's lines, and it has no series_by")
        return self

    @computed_field
    @property
    def label_key(self) -> str:  # i18n key, by convention (spec §9); not settable in config
        return f"panels.{self.id}"


_PAGE_ID = re.compile(r"[a-z0-9_-]+")  # a URL segment as-is: no encoding, no case folding
_TARGET_ID = re.compile(r"[A-Za-z0-9_-]+")  # lower-cased into its URL segment
_APP_ROUTES = {"login", "logout", "api", "config", "docs", "redoc", "healthz", "assets", "methodology", "embeds"}


def page_path(target_id: str, page_id: str) -> str:
    # Derived, never configured (spec §6.1): unique because target ids and page ids are.
    return f"/{target_id.lower()}/{page_id}"


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    panels: list[Panel] = Field(default_factory=list)
    # A page the deployment writes itself, shown in a frame: a path under site.embeds_dir.
    embed: str | None = None

    @computed_field
    @property
    def label_key(self) -> str:
        return f"pages.{self.id}"

    @field_validator("id")
    @classmethod
    def _url_safe(cls, page_id: str) -> str:
        if not _PAGE_ID.fullmatch(page_id):
            raise ValueError(f"page id {page_id!r} must be lower-case letters, digits, '-' or '_'")
        return page_id

    @model_validator(mode="after")
    def _embed_or_panels(self) -> "Page":
        if self.embed is not None and self.panels:
            raise ValueError(f"page {self.id!r} has an embed and panels; it shows one or the other")
        return self

    @model_validator(mode="after")
    def _unique_panel_ids(self) -> "Page":
        ids = [panel.id for panel in self.panels]
        if len(ids) != len(set(ids)):
            raise ValueError(f"page {self.id!r} has duplicate panel ids")
        return self


class Target(BaseModel):
    # A surveillance subject, usually a pathogen registry key, so tabs, phases and tiles share one key. A tab that isn't
    # one shows only syndromic series (illness of any cause, like ILI), or nothing yet (AMR, announced before its data);
    # its id need only be its own URL segment.
    model_config = ConfigDict(extra="forbid")
    id: str
    pages: list[Page] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _url_safe(cls, target_id: str) -> str:
        if not _TARGET_ID.fullmatch(target_id) or target_id.lower() in _APP_ROUTES:
            raise ValueError(f"target id {target_id!r} must be letters, digits, '-' or '_', and not an app route")
        return target_id

    @computed_field
    @property
    def label_key(self) -> str:
        return f"targets.{self.id}"

    @model_validator(mode="after")
    def _unique_page_ids(self) -> "Target":
        # An id names a page within its target's tab row, so it may repeat across targets.
        ids = [page.id for page in self.pages]
        if len(ids) != len(set(ids)):
            raise ValueError(f"target {self.id!r} has duplicate page ids")
        return self


class LocationOption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(min_length=1)  # a feed `location`, e.g. "Greece"; "" would mean no filter (all regions)
    label_key: str | None = None


class LocationFilter(BaseModel):
    # The header's Region selector.
    model_config = ConfigDict(extra="forbid")
    default: str
    options: list[LocationOption] = Field(min_length=1)

    @model_validator(mode="after")
    def _default_offered_and_unique(self) -> "LocationFilter":
        values = [o.value for o in self.options]
        if len(values) != len(set(values)):
            raise ValueError("location options must be unique")
        if self.default not in values:
            raise ValueError(f"location default {self.default!r} is not one of the options {values}")
        return self


class DateRangeFilter(BaseModel):
    # The header's Date range control; always on, since every feed is weekly.
    model_config = ConfigDict(extra="forbid")
    default_weeks: PositiveInt | Literal["all"] = 52  # counted back from the feed's latest week


class Surveillance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The surveillance year, e.g. 21 for W21-W20 respiratory seasons: the date presets and the analytics'
    # season boundary read this one field, so they can't disagree. W53 is excluded because most years lack one.
    year_start_week: int = Field(default=1, ge=1, le=52)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location: LocationFilter | None = None
    date_range: DateRangeFilter = Field(default_factory=DateRangeFilter)


class FeedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)  # the client drops empty query params, so "" could never be requested
    profile: str
    dir: str
    assessments: str | None = None  # Status/Trend tables for this feed's series (spec §6.3)



_ADDITIVE = ("indicators", "units", "qualities", "count_units", "censored_qualities", "pathogen_specific")


class ProfileExtension(BaseModel):
    """Additive vocabulary on a built-in profile (spec §6.2.1): data valid under the base stays valid."""
    model_config = ConfigDict(extra="forbid")
    extends: str
    indicators: set[str] = set()
    units: set[str] = set()
    dimension_vocab: dict[str, set[str]] = {}
    qualities: set[str] = set()
    count_units: set[str] = set()
    censored_qualities: set[str] = set()
    pathogen_specific: set[str] = set()
    denominators: list[DenominatorRule] = []

    @field_validator("extends")
    @classmethod
    def _built_in(cls, name: str) -> str:
        if name not in PROFILES:
            raise ValueError(f"extends {name!r}, which is not a built-in profile; one of {sorted(PROFILES)}")
        return name

    def build(self, name: str) -> Profile:
        base = PROFILES[self.extends]
        vocab = dict(base.dimension_vocab)
        for dim, values in self.dimension_vocab.items():
            if dim == "pathogen":
                raise ValueError(f"profile {name!r}: the pathogen vocabulary is the shared registry, not extensible")
            if dim not in base.dimension_keys:
                # A new key would change how this profile's series are identified.
                raise ValueError(f"profile {name!r}: {dim!r} is not a dimension of {base.name}")
            if dim not in vocab:
                raise ValueError(f"profile {name!r}: dimension {dim!r} of {base.name} is already unconstrained")
            vocab[dim] = vocab[dim] | values
        # Every additive set field the same way, so a new one can't be left out.
        added = {f: getattr(base, f) | getattr(self, f) for f in _ADDITIVE}
        taken = {(d.rate, d.unit) for d in base.denominators}
        for rule in self.denominators:
            # denominator_for takes the first match, so a second rule for one rate and unit would be ignored, and
            # reordering the two would change the fit unseen by the run settings.
            if (rule.rate, rule.unit) in taken:
                raise ValueError(f"profile {name!r}: a second denominator rule for {rule.rate} "
                                 f"({rule.unit or 'any unit'})")
            taken.add((rule.rate, rule.unit))
            if rule.rate not in added["indicators"]:
                raise ValueError(f"profile {name!r}: denominator rule for unknown indicator {rule.rate!r}")
            if rule.denominator not in added["indicators"]:
                raise ValueError(f"profile {name!r}: denominator {rule.denominator!r} is not an indicator")
            if rule.unit is not None and rule.unit not in added["units"]:
                raise ValueError(f"profile {name!r}: unit {rule.unit!r} of the {rule.rate} rule is not a unit")
        return base.model_copy(update={
            "name": name, "version": f"{base.version}+{name}", **added, "dimension_vocab": vocab,
            "denominators": [*base.denominators, *self.denominators]})


class PhaseStreamsEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pathogen: str
    location: str = Field(min_length=1)
    method: str = "aedseo"
    streams: dict[str, str]  # role -> "<page>/<panel>" under the pathogen's target


class WaveEnd(BaseModel):
    # When aedseo closes a wave: after this many weeks of decline, all below this burden level's upper edge.
    # Defaults are aedseo's own; a country's series may need others to split back-to-back waves.
    model_config = ConfigDict(extra="forbid", frozen=True)
    steps_with_decrease: PositiveInt = 2
    burden_level_decrease: Literal["very low", "low", "medium", "high"] = "low"


class AedseoConfig(BaseModel):
    # aedseo's own settings that depend on the data, in its names and level vocabulary.
    model_config = ConfigDict(extra="forbid")
    wave_end: WaveEnd = Field(default_factory=WaveEnd)
    panels: list[str] | None = None   # "<target>/<page>/<panel>" it grades; None = every single-series panel


class MemConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # MEM's own season window, so its thresholds can match those of an outside source laid out on another one.
    season_start_week: int = Field(40, ge=1, le=52)
    seasons: int = Field(5, ge=2)   # past seasons each season's thresholds come from; R's mem fits from two or more
    panels: list[str] | None = None


class AnalyticsConfig(BaseModel):
    # Policy choices of the analytics component (spec §6.3.1), whatever the method; a method's data-dependent
    # settings sit under its name, and its other statistical settings stay in code.
    model_config = ConfigDict(extra="forbid")
    min_seasons: PositiveInt = 3
    wave_pathogens: list[str] = Field(default_factory=lambda: ["SARS-CoV-2"])
    methods: list[str] = Field(default_factory=lambda: ["aedseo"], min_length=1)   # graded; the first is the default
    aedseo: AedseoConfig = Field(default_factory=AedseoConfig)
    mem: MemConfig = Field(default_factory=MemConfig)
    phase_streams: list[PhaseStreamsEntry] = Field(default_factory=list)


class DataConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feeds: list[FeedConfig] = Field(min_length=1)
    phases: str | None = None  # the pathogen-level phase CSV, one per dashboard (spec §6.3)
    phase_streams: str | None = None  # the series behind each computed phase (spec §6.3)

    @model_validator(mode="after")
    def _unique_ids(self) -> "DataConfig":
        ids = [f.id for f in self.feeds]
        if len(ids) != len(set(ids)):
            raise ValueError("feed ids must be unique")
        # Each feed's tables are written there whole: a shared dir would keep only the last feed's.
        dirs = [Path(f.assessments).resolve() for f in self.feeds if f.assessments]
        if len(dirs) != len(set(dirs)):
            raise ValueError("each feed needs its own assessments dir")
        return self


def _panel_problem(panel: Panel, profiles: dict) -> str | None:
    q = panel.query
    profile = profiles.get(q.feed)
    if profile is None:
        return f"feed {q.feed!r} is not configured under data.feeds"
    if q.indicator not in profile.indicators:
        return f"unknown indicator {q.indicator!r} for feed {q.feed!r} ({profile.name})"
    for dim, value in q.dimensions.items():
        if dim not in profile.dimension_keys:
            return f"{dim!r} is not a dimension of feed {q.feed!r} ({profile.name})"
        allowed = profile.vocab(dim)
        if allowed is not None and value not in allowed:
            return f"{dim} {value!r} not allowed for feed {q.feed!r} ({profile.name})"
        # e.g. fluA with pathogen RSV: each value is valid, but no row can carry both, so the panel would
        # read as "no data" rather than as a config mistake.
        implied = profile.indicator_implies.get(q.indicator, {}).get(dim)
        if implied is not None and value != implied:
            return f"{implies_message(q.indicator, dim, implied)}, not {value!r}"
    if panel.series_by is not None and panel.series_by not in profile.dimension_keys:
        return f"series_by {panel.series_by!r} is not a dimension of feed {q.feed!r} ({profile.name})"
    return None


class Config(BaseModel):
    schema_version: str
    site: SiteConfig
    branding: Branding = Field(default_factory=Branding)
    targets: list[Target] = Field(default_factory=list)
    filters: Filters = Field(default_factory=Filters)
    surveillance: Surveillance = Field(default_factory=Surveillance)
    analytics: AnalyticsConfig = Field(default_factory=AnalyticsConfig)
    profiles: dict[str, ProfileExtension] = Field(default_factory=dict)   # server-only, like data
    # Server-only: neither projection below references it, so it never reaches the client.
    data: DataConfig | None = None
    _profiles: dict[str, Profile] = PrivateAttr(default_factory=dict)

    # First of the validators: the ones after it read feeds' profiles through self.profile().
    @model_validator(mode="after")
    def _resolve_profiles(self) -> "Config":
        if shadowing := set(self.profiles) & set(PROFILES):
            raise ValueError(f"profiles {sorted(shadowing)} would shadow a built-in profile; name the extension apart")
        self._profiles = {**PROFILES, **{name: ext.build(name) for name, ext in self.profiles.items()}}
        for feed in self.data.feeds if self.data else []:
            if feed.profile not in self._profiles:
                raise ValueError(f"feed {feed.id!r}: unknown profile {feed.profile!r}; one of {sorted(self._profiles)}")
        return self

    def profile(self, name: str) -> Profile:
        return self._profiles[name]

    def feed_profiles(self) -> dict[str, Profile]:
        return {f.id: self.profile(f.profile) for f in self.data.feeds} if self.data else {}

    @model_validator(mode="after")
    def _embeds_exist(self) -> "Config":
        for target in self.targets:
            for page in target.pages:
                if page.embed is None:
                    continue
                if self.site.embeds_dir is None:
                    raise ValueError(f"page {page.id!r} embeds {page.embed!r}, but site.embeds_dir isn't set")
                if self.site.embed_file(page.embed) is None:
                    raise ValueError(f"page {page.id!r} embeds {page.embed!r}, which isn't a file in site.embeds_dir")
        return self

    @model_validator(mode="after")
    def _unique_pages(self) -> "Config":
        # Target ids key tabs and derived paths, which lower-case them.
        target_ids = [t.id.lower() for t in self.targets]
        if len(target_ids) != len(set(target_ids)):
            raise ValueError("duplicate target ids (compared ignoring case, as their paths are)")
        return self

    @model_validator(mode="after")
    def _panels_match_their_feeds(self) -> "Config":
        # Checked here, not on the panel: only the config knows which profile a feed id means.
        profiles = self.feed_profiles()
        for target in self.targets:
            for page in target.pages:
                for panel in page.panels:
                    if panel.query is None:
                        continue
                    if (problem := _panel_problem(panel, profiles)) is not None:
                        raise ValueError(f"panel {panel.id!r} on page {page.id!r}: {problem}")
                    # Explicit, or implied by the indicator (wastewater cov is always SARS-CoV-2).
                    implied = profiles[panel.query.feed].indicator_implies.get(panel.query.indicator, {})
                    pathogen = panel.query.dimensions.get("pathogen") or implied.get("pathogen") or None
                    specific = pathogen is not None or panel.query.indicator in profiles[panel.query.feed].pathogen_specific
                    if target.id not in PATHOGENS and specific:
                        raise ValueError(f"panel {panel.id!r} on page {page.id!r} shows a pathogen's series under target "
                                         f"{target.id!r}, which isn't in the pathogen registry {sorted(PATHOGENS)}: "
                                         f"a tab that isn't a pathogen shows only syndromic series")
                    if pathogen is not None and pathogen != target.id:
                        raise ValueError(f"panel {panel.id!r} on page {page.id!r} queries pathogen {pathogen!r} "
                                         f"but sits under target {target.id!r}")
        return self

    @model_validator(mode="after")
    def _analytics_refs(self) -> "Config":
        # Checked against the registry, not the targets: the default names SARS-CoV-2, which a dashboard
        # without a COVID tab must still accept.
        if stray := set(self.analytics.wave_pathogens) - PATHOGENS:
            raise ValueError(f"analytics.wave_pathogens {sorted(stray)} are not in the pathogen registry")
        targets = {t.id for t in self.targets}
        assessed = {f.id for f in self.data.feeds if f.assessments} if self.data else set()
        for entry in self.analytics.phase_streams:
            where = f"analytics.phase_streams {entry.pathogen}/{entry.location}"
            if entry.pathogen not in targets:
                raise ValueError(f"{where}: {entry.pathogen!r} is not a configured target")
            method = METHODS.get(entry.method)
            if method is None or not method.stream_roles:
                raise ValueError(f"{where}: method {entry.method!r} derives no phase from streams")
            if entry.method not in self.analytics.methods:
                raise ValueError(f"{where}: {entry.method} isn't graded (analytics.methods)")
            if not method.waves and entry.pathogen in self.analytics.wave_pathogens:
                raise ValueError(f"{where}: {entry.method} can't phase {entry.pathogen}, which is graded in waves")
            if set(entry.streams) != set(method.stream_roles):
                raise ValueError(f"{where}: roles {sorted(entry.streams)} must be {entry.method}'s {method.stream_roles}")
            for role, ref in entry.streams.items():
                panel = self.panel(entry.pathogen, ref)
                if panel is None:
                    raise ValueError(f"{where}: {role} names no panel {ref!r} under target {entry.pathogen!r}")
                if panel.query is None or panel.series_by is not None:
                    raise ValueError(f"{where}: {role} panel {ref!r} must show a single series")
                allow = self.method_panels(entry.method)
                if allow is not None and not self._grades_series_of(allow, panel):
                    raise ValueError(f"{where}: {entry.method} doesn't grade its {role} panel {ref!r} "
                                     f"(analytics.{entry.method}.panels)")
                if panel.query.feed not in assessed:
                    raise ValueError(f"{where}: {role} panel {ref!r} reads feed {panel.query.feed!r}, "
                                     f"which has no assessments dir")
        if self.analytics.phase_streams and not (self.data and self.data.phases and self.data.phase_streams):
            raise ValueError("analytics.phase_streams writes data.phases and data.phase_streams; set both")
        return self

    def _grades_series_of(self, allow: set[str], panel: Panel) -> bool:
        # Grading is per series: any listed panel showing the same series makes this one graded too.
        key = self._canonical_query(panel.query)
        listed = (self.panel(*ref.split("/", 1)) for ref in allow)
        return any(p is not None and p.query is not None and self._canonical_query(p.query) == key for p in listed)

    def method_panels(self, method: str) -> set[str] | None:
        panels = getattr(self.analytics, method).panels
        return None if panels is None else set(panels)

    @model_validator(mode="after")
    def _graded_methods(self) -> "Config":
        methods = self.analytics.methods
        if unknown := [m for m in methods if m not in METHODS]:
            raise ValueError(f"analytics.methods: {unknown} aren't registered methods {sorted(METHODS)}")
        if len(set(methods)) != len(methods):
            raise ValueError("analytics.methods repeats a method")
        for method in METHODS:
            for ref in getattr(self.analytics, method).panels or ():
                target, _, page_panel = ref.partition("/")
                panel = self.panel(target, page_panel) if page_panel.count("/") == 1 else None
                if panel is None or panel.query is None or panel.series_by is not None:
                    raise ValueError(f"analytics.{method}.panels: {ref!r} isn't a single-series panel "
                                     f"(<target>/<page>/<panel>)")
        return self

    def panel(self, target_id: str, ref: str) -> Panel | None:
        page_id, _, panel_id = ref.partition("/")
        target = next((t for t in self.targets if t.id == target_id), None)
        page = next((p for p in target.pages if p.id == page_id), None) if target else None
        return next((x for x in page.panels if x.id == panel_id), None) if page else None

    def _canonical_query(self, query: PanelQuery) -> tuple | None:
        feed = next((f for f in self.data.feeds if f.id == query.feed), None) if self.data else None
        if feed is None:
            return None
        dims = self.profile(feed.profile).canonical(query.indicator, query.dimensions)
        return query.feed, query.indicator, tuple(sorted(dims.items()))

    def _client_page(self, target: Target, page: Page, shared: dict[tuple, list[str]], refs: dict[tuple, set[str]]) -> dict:
        keys = {p.id: key for p in page.panels if p.query and (key := self._canonical_query(p.query))}
        path = page_path(target.id, page.id)
        return {**page.model_dump(mode="json"), "path": path, "public": self.site.opens(path),
                "panels": [{**self._client_panel(x, shared, keys), "methods": self._grading(target, x, keys.get(x.id), shared, refs),
                            # Before there's a phase to read it from, the tile still names seasons or waves.
                            **({"pattern": "waves" if target.id in self.analytics.wave_pathogens else "season"}
                               if x.type == "phase" else {})}
                           for x in page.panels]}

    def _grading(self, target: Target, panel: Panel, key: tuple | None, shared: dict[tuple, list[str]],
                 refs: dict[tuple, set[str]]) -> list[str] | None:
        # The methods that grade this panel's series, so the browser can say "not graded with" rather than show another's
        # grade. Per series, as assess grades: listed on one tab, a series is graded on every tab showing it, and it's
        # graded in waves only if every tab showing it is a wave pathogen's.
        if panel.type == "phase":   # the methods with a season or wave for this pathogen
            if not self.analytics.phase_streams:
                return None   # another producer's phase tables: what they serve decides, not this config
            phased = {e.method for e in self.analytics.phase_streams if e.pathogen == target.id}
            return [m for m in self.analytics.methods if m in phased]
        if key is None or panel.series_by is not None:
            return []
        feed = next(f for f in self.data.feeds if f.id == key[0])
        if not feed.assessments:   # nothing grades it: the summary lists it as not graded, from its data
            return []
        waves = all(t in self.analytics.wave_pathogens for t in shared[key])
        return [m for m in self.analytics.methods
                if (self.method_panels(m) is None or self.method_panels(m) & refs[key]) and (METHODS[m].waves or not waves)]

    def _client_panel(self, panel: Panel, shared: dict[tuple, list[str]], page_keys: dict[str, tuple]) -> dict:
        out = panel.model_dump(mode="json")
        key = page_keys.get(panel.id)
        if key is None:
            return out
        feed, indicator, dims = key
        # A default name the library can label (spec §9): the indicator, plus only the values that tell this panel
        # from the page's other panels of the same indicator. A deployment's panels.<id> text overrides it.
        others = [dict(k[2]) for pid, k in page_keys.items() if pid != panel.id and k[:2] == (feed, indicator)]
        out["name"] = {"indicator": indicator,
                       "dimensions": {d: v for d, v in dims if any(o.get(d) != v for o in others)}}
        profile = self.profile(next(f.profile for f in self.data.feeds if f.id == feed))
        # Canonical, as phase streams are, so the summary compares a panel with a stream like for like.
        out["query"]["dimensions"] = dict(dims)
        # The overview groups by feed, then pathogen-specific vs syndromic (an indicator reported per pathogen,
        # or implying one, vs e.g. ILI), naming the tabs a syndromic series is shared across.
        implied = bool(profile.indicator_implies.get(indicator, {}).get("pathogen"))
        specific = indicator in profile.pathogen_specific or implied
        out["group"] = {"feed": feed, "kind": "pathogen_specific" if specific else "syndromic", "targets": shared[key]}
        # Whether a chart title adds the tab's pathogen: not for a syndromic series shared by every tab, nor where the
        # name already says it (a measure like fluA, or a panel told apart by pathogen type), nor where its lines are
        # several pathogens.
        out["name"]["pathogen"] = (specific and not implied and panel.series_by != "pathogen"
                                   and not any(d.startswith("pathogen") for d in out["name"]["dimensions"]))
        if profile.site_dimension and panel.series_by is None:
            out["site_by"] = profile.site_dimension   # one line (and summary row) per site where a location has several
        return out

    def bootstrap_config(self) -> dict:
        # Whitelisted slice injected pre-login: only what the shell + login page need.
        return {
            "title": self.site.title,
            "branding": self.branding.model_dump(mode="json"),
            "defaultLocale": self.site.default_locale,
            "locales": self.site.locales,
        }

    def client_config(self) -> dict:
        # Full view-model (authenticated); still excludes server-only fields.
        shared: dict[tuple, list[str]] = {}
        refs: dict[tuple, set[str]] = {}   # every panel showing a series, for the methods' allowlists
        for t in self.targets:
            for page in t.pages:
                for panel in page.panels:
                    key = self._canonical_query(panel.query) if panel.query else None
                    if key is not None and t.id not in shared.setdefault(key, []):
                        shared[key].append(t.id)
                    if key is not None and panel.series_by is None:
                        refs.setdefault(key, set()).add(f"{t.id}/{page.id}/{panel.id}")
        return {
            **self.bootstrap_config(),
            "targets": [
                {**t.model_dump(mode="json"),
                 "pages": [self._client_page(t, p, shared, refs) for p in t.pages]}
                for t in self.targets
            ],
            # The client keeps reading the year start beside the range settings it shapes.
            "filters": {**self.filters.model_dump(mode="json"),
                        "date_range": {**self.filters.date_range.model_dump(mode="json"),
                                       "year_start_week": self.surveillance.year_start_week}},
            # The graded methods, in the deployment's order: the first is the one shown by default.
            "methods": {name: METHODS[name].model_dump(mode="json", exclude={"name"}) for name in self.analytics.methods},
        }


def load_config(path: str | Path) -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config.model_validate(data)
