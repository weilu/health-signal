import pytest
from pydantic import ValidationError
from health_signal.config import (Branding, Config, DataConfig, Filters, Page, Panel, SiteConfig, Surveillance, Target,
                                  load_config, page_path)
from health_signal.methods import METHODS
from health_signal.profile import PATHOGENS


def test_load_valid_config(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text(
        "schema_version: '0.1'\n"
        "site:\n"
        "  title: 'X'\n",
        encoding="utf-8",
    )
    cfg = load_config(f)
    assert cfg.schema_version == "0.1"
    assert cfg.site.title == "X"
    assert cfg.site.default_locale == "en"      # default applied


def test_missing_required_field_raises(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("site:\n  title: 'X'\n", encoding="utf-8")   # no schema_version
    with pytest.raises(ValidationError):
        load_config(f)


def _cfg(**site_over):
    site = {"title": "Demo", "default_locale": "en", "locales": ["en", "el"]}
    site.update(site_over)
    return Config(schema_version="0.1", site=SiteConfig(**site))


def test_bootstrap_config_is_whitelisted():
    cfg = _cfg(public_paths=["/about"])
    b = cfg.bootstrap_config()
    assert b == {
        "title": "Demo",
        "branding": {"logo": None, "favicon": None, "theme": {}},
        "defaultLocale": "en",
        "locales": ["en", "el"],
    }
    # server-only fields never leak into the client payload
    assert "public_paths" not in b and "schema_version" not in b


def test_client_config_adds_structure_but_not_server_only():
    cfg = Config(
        schema_version="0.1",
        site=SiteConfig(title="Demo", public_paths=["/about"]),
        targets=[Target(id="SARS-CoV-2", pages=[Page(id="overview")])],
    )
    c = cfg.client_config()
    assert c["title"] == "Demo"
    assert c["targets"][0]["id"] == "SARS-CoV-2"
    assert c["targets"][0]["pages"][0]["path"] == "/sars-cov-2/overview"  # derived, sent as data
    assert "public_paths" not in c and "schema_version" not in c


def test_empty_targets_projects_cleanly():
    c = _cfg().client_config()
    assert c["targets"] == []


def test_default_locale_must_be_in_locales():
    # default_locale must be a configured locale (fallbackLng needs a catalog).
    with pytest.raises(ValidationError):
        SiteConfig(title="D", default_locale="el")  # locales defaults to ["en"]
    SiteConfig(title="D", default_locale="el", locales=["en", "el"])  # offered -> ok


def test_branding_projection_is_json_safe():
    import datetime, json
    cfg = Config(
        schema_version="0.1",
        site=SiteConfig(title="D"),
        branding=Branding(theme={"launched": datetime.date(2026, 1, 1)}),
    )
    # Non-JSON YAML scalars (e.g. an unquoted ISO date) must serialize cleanly downstream.
    json.dumps(cfg.bootstrap_config())
    json.dumps(cfg.client_config())


_PANEL = {"id": "p", "series_by": "survtype",
          "query": {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Influenza"}}}
_FEEDS = DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c"},
                           {"id": "wastewater", "profile": "phes_odm", "dir": "d/w"}])
# The same feeds graded: their panels' series get the methods' grades.
_GRADED = DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c", "assessments": "d/a"},
                            {"id": "wastewater", "profile": "phes_odm", "dir": "d/w", "assessments": "d/b"}])


def _with_panel(panel, data=_FEEDS):
    return Config(schema_version="1", site=SiteConfig(title="T"), data=data,
                  targets=[Target(id="Influenza", pages=[Page(id="o", panels=[Panel(**panel)])])])


def test_panel_parses_and_reaches_client_config():
    panel = _with_panel(_PANEL).client_config()["targets"][0]["pages"][0]["panels"][0]
    assert panel["query"] == {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Influenza"}}
    assert panel["series_by"] == "survtype"


def test_a_panel_is_judged_by_its_own_feeds_profile():
    query = {"indicator": "fluA", "dimensions": {"aggregation": "floMean"}}  # ODM terms, not ERVISS ones
    ww = _with_panel({"id": "w", "query": {"feed": "wastewater", **query}})
    assert ww.client_config()["targets"][0]["pages"][0]["panels"][0]["query"] == {"feed": "wastewater", **query}
    with pytest.raises(ValidationError, match="feed 'clinical'"):
        _with_panel({"id": "w", "query": {"feed": "clinical", **query}})


@pytest.mark.parametrize("bad", [
    {"query": {"feed": "clinical", "indicator": "bogus"}},                                       # not an ERVISS indicator
    {"query": {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Measles"}}},
    {"query": {"feed": "clinical", "indicator": "positivity", "dimensions": {"agee": "65+"}}},  # not an ERVISS dimension
    {"series_by": "colour"},                                                                     # not an ERVISS dimension
    {"query": {"feed": "sewage", "indicator": "positivity"}},                                    # no such feed
    {"series_by": None, "query": {"feed": "wastewater", "indicator": "fluA", "dimensions": {"survtype": "non-sentinel"}}},  # ERVISS dim on the ODM feed
    {"series_by": None, "query": {"feed": "wastewater", "indicator": "positivity"}},                                # ERVISS indicator on the ODM feed
    {"series_by": None, "query": {"feed": "wastewater", "indicator": "fluA", "dimensions": {"pathogen": "RSV"}}},  # fluA is always Influenza
])
def test_panel_config_typos_fail_at_load(bad):
    with pytest.raises(ValidationError, match="panel 'p'"):
        _with_panel({**_PANEL, **bad})


@pytest.mark.parametrize("bad", [
    {"type": "bar"},                                                                       # only timeseries exists
    {"query": {"indicator": "positivity"}},                                                # feed is required
    {"query": {"feed": "clinical", "indicator": "positivity", "pathogen": "Influenza"}},  # dimensions belong under `dimensions`
])
def test_panel_shape_errors_fail_at_load(bad):
    with pytest.raises(ValidationError):
        Panel(**{**_PANEL, **bad})


def test_panels_need_a_data_block():
    with pytest.raises(ValidationError, match="feed 'clinical'"):
        _with_panel(_PANEL, data=None)


@pytest.mark.parametrize("bad", [
    {"feeds": []},
    {"feeds": [{"id": "c", "profile": "erviss", "dir": "a"}, {"id": "c", "profile": "erviss", "dir": "b"}]},  # duplicate id
    {"feeds": [{"id": "", "profile": "erviss", "dir": "a"}]},                                                 # the client drops empty params
    {"dir": "a"},                                                                                             # the old single-feed form
    # one assessments dir for two feeds: each feed's tables would overwrite the other's
    {"feeds": [{"id": "c", "profile": "erviss", "dir": "a", "assessments": "out"},
               {"id": "d", "profile": "erviss", "dir": "b", "assessments": "./out/"}]},
])
def test_data_config_errors_fail_at_load(bad):
    with pytest.raises(ValidationError):
        DataConfig(**bad)


def test_example_config_loads():
    cfg = load_config("examples/greece.dashboard.yaml")
    assert all(p.panels for t in cfg.targets for p in t.pages)
    assert {f.id for f in cfg.data.feeds} == {"clinical", "wastewater"}
    # Every target pairs clinical and wastewater pages, one tab per source.
    assert all([p.id for p in t.pages] == ["overview", "clinical", "wastewater"] for t in cfg.targets)
    assert all([x.type for x in t.pages[0].panels] == ["phase", "summary"] for t in cfg.targets)


@pytest.mark.parametrize("bad", [
    {"query": {"feed": "clinical", "indicator": "positivity", "dimensiosn": {"age": "65+"}}},  # misspelt key
    {"seriesby": "survtype"},                               # misspelt panel key
])
def test_panel_unknown_keys_fail_at_load(bad):
    with pytest.raises(ValidationError):
        Panel(**{**_PANEL, **bad})


def test_page_unknown_key_fails_at_load():
    with pytest.raises(ValidationError):
        Page(id="o", panel=[_PANEL])  # misspelt `panels`


def _cfg_pages(*pages):
    return dict(schema_version="1", site=SiteConfig(title="T"),
                targets=[Target(id=key, pages=[p]) for key, p in zip(["SARS-CoV-2", "Influenza", "RSV"], pages)])


def test_page_ids_repeat_across_targets_but_not_within_one():
    # An id names a page inside its target's tab row; the derived paths differ by target.
    Config(**_cfg_pages(Page(id="clinical"), Page(id="clinical")))
    with pytest.raises(ValidationError, match="page id"):
        Target(id="Influenza", pages=[Page(id="clinical"), Page(id="clinical")])

def test_duplicate_target_ids_fail_at_load():
    with pytest.raises(ValidationError, match="target ids"):
        Config(schema_version="1", site=SiteConfig(title="T"),
               targets=[Target(id="Influenza", pages=[Page(id="a")]), Target(id="Influenza", pages=[Page(id="b")])])


def test_target_ids_differing_only_in_case_fail_at_load():
    # Their pages would share one lower-cased path, leaving the second target unreachable.
    with pytest.raises(ValidationError, match="target ids"):
        Config(schema_version="1", site=SiteConfig(title="T"),
               targets=[Target(id="AMR", pages=[Page(id="overview")]), Target(id="amr", pages=[Page(id="overview")])])


def test_duplicate_panel_ids_on_a_page_fail_at_load():
    with pytest.raises(ValidationError):
        Page(id="o", panels=[Panel(**_PANEL), Panel(**_PANEL)])


@pytest.mark.parametrize("key", ["location", "week_from", "week_to"])
def test_panel_query_leaves_location_and_dates_to_dashboard_filters(key):
    with pytest.raises(ValidationError):
        Panel(**{**_PANEL, "query": {"feed": "clinical", "indicator": "positivity", key: "x"}})
    with pytest.raises(ValidationError):  # nor can they hide among the dimensions
        _with_panel({**_PANEL, "query": {"feed": "clinical", "indicator": "positivity", "dimensions": {key: "x"}}})


_LOC = {"location": {"default": "Greece", "options": [{"value": "Greece", "label_key": "locations.national"}, {"value": "Attica"}]}}


def test_location_filter_reaches_client_config():
    cfg = Config(schema_version="1", site=SiteConfig(title="T"), filters=Filters(**_LOC))
    loc = cfg.client_config()["filters"]["location"]
    assert loc["default"] == "Greece" and [o["value"] for o in loc["options"]] == ["Greece", "Attica"]


@pytest.mark.parametrize("bad", [
    {"default": "Crete", "options": [{"value": "Greece"}]},                  # default not offered
    {"default": "Greece", "options": [{"value": "Greece"}, {"value": "Greece"}]},  # duplicate option
    {"default": "Greece", "options": []},                                    # nothing to choose
    {"default": "Greece", "options": [{"value": "Greece"}, {"value": ""}]},  # "" would query every region
])
def test_location_filter_typos_fail_at_load(bad):
    with pytest.raises(ValidationError):
        Filters(location=bad)


def test_no_location_filter_is_allowed():
    cfg = Config(schema_version="1", site=SiteConfig(title="T"))
    assert cfg.client_config()["filters"]["location"] is None


def test_date_range_reaches_the_client_even_when_omitted():
    # The frontend reads filters.date_range unguarded, so an omitted block must still arrive.
    omitted = Config(schema_version="1", site=SiteConfig(title="T")).client_config()["filters"]["date_range"]
    assert isinstance(omitted, dict)
    configured = Config(schema_version="1", site=SiteConfig(title="T"),
                        filters=Filters(date_range={"default_weeks": "all"}), surveillance={"year_start_week": 21})
    assert configured.client_config()["filters"]["date_range"] == {"default_weeks": "all", "year_start_week": 21}


@pytest.mark.parametrize("bad", [
    {"default_weeks": 0},          # no weeks to show
    {"default_weeks": "forever"},  # only a count or "all"
    {"year_start_week": 21},       # the surveillance year's setting, not the range control's
])
def test_date_range_typos_fail_at_load(bad):
    with pytest.raises(ValidationError):
        Filters(date_range=bad)


@pytest.mark.parametrize("week", [0, 53])   # most years have no W53 to start on
def test_surveillance_year_start_is_a_real_week(week):
    with pytest.raises(ValidationError):
        Surveillance(year_start_week=week)


def _analytics_cfg(analytics, data=None):
    feeds = data or DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c", "assessments": "d/a"}],
                               phases="p.csv", phase_streams="s.csv")
    page = {"id": "clinical", "panels": [
        {"id": "ili", "query": {"feed": "clinical", "indicator": "ILIconsultationrate",
                                "dimensions": {"survtype": "primary care sentinel", "age": "total"}}},
        {"id": "split", "series_by": "age", "query": {"feed": "clinical", "indicator": "detections",
                                                      "dimensions": {"survtype": "non-sentinel", "pathogen": "Influenza"}}},
        {"id": "sari", "query": {"feed": "clinical", "indicator": "SARIrate",
                                 "dimensions": {"survtype": "SARI syndromic", "age": "total"}}}]}
    return Config(schema_version="1", site=SiteConfig(title="T"), data=feeds,
                  targets=[{"id": "Influenza", "pages": [page]}], analytics=analytics)


_STREAMS = {"pathogen": "Influenza", "location": "Greece", "streams": {"cases": "clinical/ili", "admissions": "clinical/sari"}}


def test_phase_streams_resolve_to_single_series_panels():
    cfg = _analytics_cfg({"phase_streams": [_STREAMS]})
    assert cfg.panel("Influenza", "clinical/sari").id == "sari"
    assert cfg.panel("Influenza", "clinical/nope") is None and cfg.panel("RSV", "clinical/sari") is None


@pytest.mark.parametrize("entry, message", [
    ({**_STREAMS, "streams": {"cases": "clinical/ili"}}, "roles"),                                   # admissions missing
    ({**_STREAMS, "streams": {**_STREAMS["streams"], "community": "clinical/ili"}}, "roles"),        # not an aedseo role
    ({**_STREAMS, "streams": {**_STREAMS["streams"], "cases": "clinical/nope"}}, "no panel"),
    ({**_STREAMS, "streams": {**_STREAMS["streams"], "cases": "clinical/split"}}, "single series"),  # series_by
    ({**_STREAMS, "pathogen": "RSV"}, "target"),
    ({**_STREAMS, "method": "mem"}, "isn't graded"),                                                # not in analytics.methods
])
def test_bad_phase_streams_fail_at_load(entry, message):
    with pytest.raises(ValidationError, match=message):
        _analytics_cfg({"phase_streams": [entry]})


def test_a_mem_season_pairs_streams_mem_grades():
    _analytics_cfg({"methods": ["aedseo", "mem"], "phase_streams": [{**_STREAMS, "method": "mem"}]})
    with pytest.raises(ValidationError, match="mem doesn't grade"):
        _analytics_cfg({"methods": ["aedseo", "mem"], "mem": {"panels": ["Influenza/clinical/ili"]},
                        "phase_streams": [{**_STREAMS, "method": "mem"}]})
    with pytest.raises(ValidationError, match="waves"):
        _analytics_cfg({"methods": ["aedseo", "mem"], "wave_pathogens": ["Influenza"],
                        "phase_streams": [{**_STREAMS, "method": "mem"}]})


def test_phase_streams_need_assessed_feeds_and_output_paths():
    no_dir = DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c"}], phases="p.csv", phase_streams="s.csv")
    with pytest.raises(ValidationError, match="assessments"):
        _analytics_cfg({"phase_streams": [_STREAMS]}, data=no_dir)
    no_out = DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c", "assessments": "d/a"}])
    with pytest.raises(ValidationError, match="data.phases"):
        _analytics_cfg({"phase_streams": [_STREAMS]}, data=no_out)


def test_wave_pathogens_must_be_registry_pathogens():
    with pytest.raises(ValidationError, match="wave_pathogens"):
        _analytics_cfg({"wave_pathogens": ["COVID-19"]})
    _analytics_cfg({"wave_pathogens": ["RSV"]})   # no RSV tab here, and that's fine


def test_label_keys_follow_ids():
    # Spec §9: config carries stable ids; the label key always follows from the id.
    target = Target(id="SARS-CoV-2", pages=[Page(id="clinical")])
    assert (target.label_key, target.pages[0].label_key) == ("targets.SARS-CoV-2", "pages.clinical")
    panel = Panel(id="hospital_admissions", query={"feed": "clinical", "indicator": "deaths"})
    assert panel.label_key == "panels.hospital_admissions"
    assert _with_panel(_PANEL).client_config()["targets"][0]["label_key"] == "targets.Influenza"  # sent to the client


@pytest.mark.parametrize("build", [
    lambda: Target(id="SARS-CoV-2", label_key="targets.other"),
    lambda: Page(id="clinical", label_key="pages.other"),
    lambda: Panel(id="deaths", query={"feed": "clinical", "indicator": "deaths"}, label_key="panels.other"),
])
def test_label_keys_cannot_be_overridden(build):
    with pytest.raises(ValidationError):
        build()


def _tab(target_id, query):
    return Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS,
                  targets=[Target(id=target_id, pages=[Page(id="clinical", panels=[Panel(id="p", query=query)])])])


def test_a_tab_that_is_not_a_pathogen_shows_syndromic_series():
    # ILI and SARI rates count illness of any cause, so they need a tab of their own rather than a pathogen's.
    target = _tab("syndromic", {"feed": "clinical", "indicator": "ILIconsultationrate",
                                "dimensions": {"survtype": "primary care syndromic", "age": "total"}}).targets[0]
    assert page_path(target.id, "clinical") == "/syndromic/clinical"


@pytest.mark.parametrize("query", [
    {"feed": "clinical", "indicator": "deaths"},                                               # reported per pathogen
    {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Influenza"}},  # names one
    {"feed": "wastewater", "indicator": "cov", "dimensions": {"aggregation": "floMean"}},     # implies one
])
def test_a_tab_that_is_not_a_pathogen_cant_show_a_pathogen_s_series(query):
    with pytest.raises(ValidationError, match="pathogen registry"):
        _tab("covid", query)


def test_a_target_with_no_panels_yet_takes_any_url_safe_id():
    # A tab announced before its data arrives (AMR) has no series to key phases or tiles to.
    target = Target(id="AMR", pages=[Page(id="overview")])
    assert page_path(target.id, "overview") == "/amr/overview"


@pytest.mark.parametrize("target_id", ["Login", "api", "methodology", "a/b", "a b", ""])
def test_a_target_id_cannot_shadow_an_app_route_or_leave_its_url_segment(target_id):
    with pytest.raises(ValidationError):
        Target(id=target_id, pages=[Page(id="overview")])


@pytest.mark.parametrize("page_id", ["Clinical", "clin ical", "a/b", ""])
def test_page_ids_must_be_url_safe(page_id):
    with pytest.raises(ValidationError):
        Page(id=page_id)


@pytest.mark.parametrize("public_paths,expected", [([], [False, False]), (["/rsv/overview"], [True, False]), (["/"], [True, True])])
def test_each_page_says_whether_the_login_gate_opens_it(public_paths, expected):
    # The tabs lock what the server gates, from the same prefixes.
    config = Config(schema_version="1", site=SiteConfig(title="T", public_paths=public_paths),
                    targets=[Target(id="RSV", pages=[Page(id="overview"), Page(id="clinical")])])
    assert [p["public"] for p in config.client_config()["targets"][0]["pages"]] == expected


def test_page_paths_are_derived_from_ids():
    assert page_path("SARS-CoV-2", "clinical") == "/sars-cov-2/clinical"
    with pytest.raises(ValidationError):
        Page(id="clinical", path="/x/y")  # paths are not configurable


def test_no_pathogen_key_shadows_an_app_route():
    assert not {k.lower() for k in PATHOGENS} & {"login", "logout", "config", "api", "docs", "redoc", "openapi.json", "healthz", "assets"}


def test_a_panel_must_query_its_targets_pathogen():
    with pytest.raises(ValidationError, match="target 'Influenza'"):
        _with_panel({**_PANEL, "query": {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "RSV"}}})


def test_methods_reach_the_client():
    methods = Config(schema_version="1", site=SiteConfig(title="T")).client_config()["methods"]
    # The graded methods, minus their name (the key already says it).
    assert methods == {"aedseo": METHODS["aedseo"].model_dump(mode="json", exclude={"name"})}   # graded by default


def test_feeds_and_phases_take_optional_assessment_dirs():
    data = DataConfig(feeds=[{"id": "c", "profile": "erviss", "dir": "a", "assessments": "a/assessed"}], phases="p")
    assert (data.feeds[0].assessments, data.phases) == ("a/assessed", "p")
    assert DataConfig(feeds=[{"id": "c", "profile": "erviss", "dir": "a"}]).phases is None


def test_a_pmmov_panel_cannot_name_a_pathogen():
    with pytest.raises(ValidationError, match="carries no pathogen"):
        _with_panel({"id": "w", "query": {"feed": "wastewater", "indicator": "ppmv",
                                          "dimensions": {"aggregation": "me", "pathogen": "Influenza"}}})


def test_a_pmmov_panel_sits_under_any_target():
    _with_panel({"id": "w", "query": {"feed": "wastewater", "indicator": "ppmv", "dimensions": {"aggregation": "me"}}})


def test_a_panel_whose_indicator_implies_another_pathogen_fails():
    # cov is always SARS-CoV-2, so under the Influenza target it would show COVID data.
    with pytest.raises(ValidationError, match="target 'Influenza'"):
        _with_panel({"id": "w", "query": {"feed": "wastewater", "indicator": "cov", "dimensions": {"aggregation": "floMean"}}})


def test_overview_panels_take_no_query():
    _with_panel({"id": "phase", "type": "phase"})
    _with_panel({"id": "summary", "type": "summary"})


@pytest.mark.parametrize("bad", [
    {"id": "phase", "type": "phase", "query": {"feed": "clinical", "indicator": "deaths"}},
    {"id": "summary", "type": "summary", "series_by": "age"},
    {"id": "deaths", "type": "timeseries"},  # a time series needs its query
    {"id": "summary", "type": "summary", "y_scale": "log"},  # only a chart has an axis
    {"id": "deaths", "query": {"feed": "clinical", "indicator": "deaths"}, "y_scale": "sqrt"},
])
def test_panel_kinds_check_their_fields(bad):
    with pytest.raises(ValidationError):
        _with_panel(bad)


def test_client_panel_queries_drop_the_pathogen_their_indicator_implies():
    # The same canonical form as phase streams, so the two compare equal in the summary.
    cfg = Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS,
                 targets=[Target(id="SARS-CoV-2", pages=[Page(id="w", panels=[Panel(**{"id": "cov", "query": {
                     "feed": "wastewater", "indicator": "cov", "dimensions": {"aggregation": "floMean", "pathogen": "SARS-CoV-2"}}})])])])
    query = cfg.client_config()["targets"][0]["pages"][0]["panels"][0]["query"]
    assert query["dimensions"] == {"aggregation": "floMean"}


def test_client_panels_carry_their_summary_group():
    # Grouped as the overview shows them: pathogen-specific vs syndromic clinical, and which tabs
    # share a syndromic series.
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate", "dimensions": {"survtype": "primary care sentinel", "age": "total"}}
    adm = {"feed": "clinical", "indicator": "hospitaladmissions",
           "dimensions": {"survtype": "non-sentinel", "pathogen": "Influenza", "age": "total"}}
    ww = {"feed": "wastewater", "indicator": "fluA", "dimensions": {"aggregation": "floMean"}}
    cfg = Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS, targets=[
        Target(id="Influenza", pages=[Page(id="c", panels=[Panel(id="ili", query=ili), Panel(id="adm", query=adm),
                                                           Panel(id="ww", query=ww)])]),
        Target(id="RSV", pages=[Page(id="c", panels=[Panel(id="ili", query=ili)])])])
    groups = {p["id"]: p["group"] for p in cfg.client_config()["targets"][0]["pages"][0]["panels"]}
    assert groups == {"ili": {"feed": "clinical", "kind": "syndromic", "targets": ["Influenza", "RSV"]},
                      "adm": {"feed": "clinical", "kind": "pathogen_specific", "targets": ["Influenza"]},
                      "ww": {"feed": "wastewater", "kind": "pathogen_specific", "targets": ["Influenza"]}}


def test_a_panel_is_named_by_its_indicator_and_what_sets_it_apart_on_its_page():
    # The library can label indicators and dimension values but not a deployment's panel ids, so a panel's default
    # name is built from its query: its indicator, plus only the values that tell it from same-indicator panels.
    pos = lambda survtype: {"feed": "clinical", "indicator": "positivity",
                            "dimensions": {"survtype": survtype, "pathogen": "Influenza", "age": "total"}}
    icu = lambda ptype: {"feed": "clinical", "indicator": "ICUadmissions",
                         "dimensions": {"survtype": "non-sentinel", "pathogen": "Influenza", "pathogentype": ptype,
                                        "age": "total"}}
    adm = {"feed": "clinical", "indicator": "hospitaladmissions",
           "dimensions": {"survtype": "non-sentinel", "pathogen": "Influenza", "age": "total"}}
    cfg = Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS, targets=[
        Target(id="Influenza", pages=[Page(id="c", panels=[
            Panel(id="sari", query=pos("SARI virological")), Panel(id="sentinel", query=pos("primary care sentinel")),
            Panel(id="icu_a", query=icu("Influenza A")), Panel(id="icu_b", query=icu("Influenza B")),
            Panel(id="adm", query=adm), Panel(id="overview", type="summary")])])])
    names = {p["id"]: p.get("name") for p in cfg.client_config()["targets"][0]["pages"][0]["panels"]}
    assert names == {
        "sari": {"indicator": "positivity", "dimensions": {"survtype": "SARI virological"}, "pathogen": True},
        "sentinel": {"indicator": "positivity", "dimensions": {"survtype": "primary care sentinel"}, "pathogen": True},
        "icu_a": {"indicator": "ICUadmissions", "dimensions": {"pathogentype": "Influenza A"}, "pathogen": False},
        "icu_b": {"indicator": "ICUadmissions", "dimensions": {"pathogentype": "Influenza B"}, "pathogen": False},
        "adm": {"indicator": "hospitaladmissions", "dimensions": {}, "pathogen": True},
        "overview": None}


def test_a_chart_title_names_the_tabs_pathogen_only_where_the_panel_does_not():
    # "Hospital admissions · COVID-19 (Attica)" keeps context after scrolling past the tabs, but a syndromic series
    # (shared by every tab), a measure that names its pathogen (fluA), a panel told apart by type, or one split into a
    # line per pathogen mustn't repeat it.
    q = lambda feed, indicator, **dims: {"feed": feed, "indicator": indicator, "dimensions": dims}
    icu = lambda ptype: q("clinical", "ICUadmissions", survtype="non-sentinel", pathogen="Influenza", pathogentype=ptype,
                          age="total")
    cfg = Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS, targets=[
        Target(id="Influenza", pages=[Page(id="c", panels=[
            Panel(id="adm", query=q("clinical", "hospitaladmissions", survtype="non-sentinel", pathogen="Influenza",
                                    age="total")),
            Panel(id="ili", query=q("clinical", "ILIconsultationrate", survtype="primary care sentinel", age="total")),
            Panel(id="ww", query=q("wastewater", "fluA", aggregation="floMean")),
            Panel(id="icu_a", query=icu("Influenza A")), Panel(id="icu_b", query=icu("Influenza B")),
            Panel(id="by_pathogen", query=q("clinical", "deaths", survtype="non-sentinel", age="total"),
                  series_by="pathogen")])])])
    named = {p["id"]: p["name"]["pathogen"] for p in cfg.client_config()["targets"][0]["pages"][0]["panels"]}
    assert named == {"adm": True, "ili": False, "ww": False, "icu_a": False, "icu_b": False, "by_pathogen": False}


def test_a_chart_can_ask_for_a_log_axis_and_is_linear_otherwise():
    # Wastewater loads span orders of magnitude, so a deployment can put them on a log axis; counts stay linear.
    q = {"feed": "clinical", "indicator": "deaths"}
    assert Panel(id="ww", query=q, y_scale="log").y_scale == "log"
    assert Panel(id="deaths", query=q).y_scale == "linear"



def _two_panel_config(analytics=None):
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate",
           "dimensions": {"survtype": "primary care syndromic", "age": "total"}}
    pos = {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Influenza"}}
    return Config(schema_version="1", site=SiteConfig(title="T"), data=_GRADED, analytics=analytics or {}, targets=[
        Target(id="Influenza", pages=[Page(id="c", panels=[Panel(id="ili", query=ili),
                                                           Panel(id="split", query=pos, series_by="survtype")])])])


def test_a_method_grades_every_single_series_panel_unless_it_lists_some():
    cfg = _two_panel_config({"methods": ["aedseo", "mem"], "mem": {"panels": ["Influenza/c/ili"]}})
    assert cfg.method_panels("aedseo") is None
    assert cfg.method_panels("mem") == {"Influenza/c/ili"}


@pytest.mark.parametrize("ref", ["Influenza/c/nope", "Influenza/x/ili", "RSV/c/ili", "Influenza/c/split", "c/ili"])
def test_an_allowlist_names_existing_single_series_panels(ref):
    with pytest.raises(ValidationError, match="panels"):
        _two_panel_config({"methods": ["aedseo", "mem"], "mem": {"panels": [ref]}})


@pytest.mark.parametrize("methods", [[], ["aedseo", "aedseo"], ["mem", "nope"]])
def test_graded_methods_are_registered_and_distinct(methods):
    with pytest.raises(ValidationError, match="methods"):
        _two_panel_config({"methods": methods})


def test_the_browser_gets_the_graded_methods_and_which_grade_each_panel():
    c = _two_panel_config({"methods": ["mem", "aedseo"], "aedseo": {"panels": ["Influenza/c/ili"]}}).client_config()
    assert list(c["methods"]) == ["mem", "aedseo"]   # the deployment's order: the first is the default
    panels = {p["id"]: p["methods"] for p in c["targets"][0]["pages"][0]["panels"]}
    assert panels == {"ili": ["mem", "aedseo"], "split": []}


def test_mem_doesnt_grade_a_series_only_a_wave_pathogens_tab_shows():
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate",
           "dimensions": {"survtype": "primary care syndromic", "age": "total"}}
    c = Config(schema_version="1", site=SiteConfig(title="T"), data=_GRADED, analytics={"methods": ["aedseo", "mem"]},
               targets=[Target(id="SARS-CoV-2", pages=[Page(id="c", panels=[Panel(id="ili", query=ili)])])]).client_config()
    assert c["targets"][0]["pages"][0]["panels"][0]["methods"] == ["aedseo"]


def test_every_tab_showing_a_graded_series_shows_its_grade():
    # Grading is per series: ILI listed on the influenza tab is the same series on the COVID tab, and it isn't graded in
    # waves while a seasonal tab shows it.
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate",
           "dimensions": {"survtype": "primary care syndromic", "age": "total"}}
    adm = {"feed": "clinical", "indicator": "hospitaladmissions", "dimensions": {"pathogen": "SARS-CoV-2"}}
    targets = [Target(id="SARS-CoV-2", pages=[Page(id="c", panels=[Panel(id="ili", query=ili), Panel(id="adm", query=adm)])]),
               Target(id="Influenza", pages=[Page(id="c", panels=[Panel(id="ili", query=ili)])])]
    for analytics in ({"methods": ["aedseo", "mem"], "mem": {"panels": ["Influenza/c/ili"]}}, {"methods": ["aedseo", "mem"]}):
        c = Config(schema_version="1", site=SiteConfig(title="T"), data=_GRADED, analytics=analytics, targets=targets).client_config()
        covid = {p["id"]: p["methods"] for p in c["targets"][0]["pages"][0]["panels"]}
        assert covid == {"ili": ["aedseo", "mem"], "adm": ["aedseo"]}


def test_a_phase_panel_is_graded_by_the_methods_that_phase_its_pathogen():
    def with_overview(streams):
        cfg = _analytics_cfg({"methods": ["aedseo", "mem"], "phase_streams": streams})
        return cfg.model_copy(update={"targets": [Target(id="Influenza", pages=[
            *cfg.targets[0].pages, Page(id="overview", panels=[Panel(id="phase", type="phase")])])]})
    both = with_overview([_STREAMS, {**_STREAMS, "method": "mem"}]).client_config()
    assert _panel(both, "phase")["methods"] == ["aedseo", "mem"]
    assert _panel(with_overview([_STREAMS]).client_config(), "phase")["methods"] == ["aedseo"]
    # Whether the pathogen has seasons or waves, for the tile to name before there's any phase to read it from.
    assert _panel(both, "phase")["pattern"] == "season"


def test_a_chart_on_a_feed_without_assessments_is_graded_by_no_method():
    # Nothing grades its series, so the summary lists it as not graded, from its data, rather than look for grades.
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate", "dimensions": {"survtype": "primary care syndromic", "age": "total"}}
    c = Config(schema_version="1", site=SiteConfig(title="T"), data=_FEEDS, analytics={"methods": ["aedseo", "mem"]},
               targets=[Target(id="Influenza", pages=[Page(id="c", panels=[Panel(id="ili", query=ili)])])]).client_config()
    assert _panel(c, "ili")["methods"] == []


def test_key_signals_follow_the_served_phases_when_another_producer_writes_them():
    # Without phase_streams to say which methods phase a pathogen, the served tables decide, so the panel isn't hidden.
    cfg = _analytics_cfg({"methods": ["aedseo", "mem"]})
    cfg = cfg.model_copy(update={"targets": [Target(id="Influenza", pages=[
        *cfg.targets[0].pages, Page(id="overview", panels=[Panel(id="phase", type="phase")])])]})
    assert _panel(cfg.client_config(), "phase")["methods"] is None


def test_a_stream_may_be_any_panel_showing_a_series_the_method_grades():
    # Grading is per series: an allowlist naming one panel grades the series every panel of it shows.
    ili = {"feed": "clinical", "indicator": "ILIconsultationrate", "dimensions": {"survtype": "primary care sentinel", "age": "total"}}
    sari = {"feed": "clinical", "indicator": "SARIrate", "dimensions": {"survtype": "SARI syndromic", "age": "total"}}
    Config(schema_version="1", site=SiteConfig(title="T"),
           data=DataConfig(feeds=[{"id": "clinical", "profile": "erviss", "dir": "d/c", "assessments": "d/a"}],
                           phases="p.csv", phase_streams="s.csv"),
           targets=[{"id": "Influenza", "pages": [
               {"id": "clinical", "panels": [{"id": "ili", "query": ili}, {"id": "sari", "query": sari}]},
               {"id": "overview", "panels": [{"id": "ili_again", "query": ili}]}]}],
           analytics={"methods": ["aedseo", "mem"], "mem": {"panels": ["Influenza/clinical/ili", "Influenza/clinical/sari"]},
                      "phase_streams": [{**_STREAMS, "method": "mem", "streams": {"cases": "overview/ili_again",
                                                                                 "admissions": "clinical/sari"}}]})


def _panel(client, panel_id):
    return next(p for t in client["targets"] for page in t["pages"] for p in page["panels"] if p["id"] == panel_id)


def test_a_split_chart_can_start_with_some_lines_shown():
    q = {"feed": "clinical", "indicator": "positivity", "dimensions": {"pathogen": "Influenza"}}
    assert Panel(id="p", query=q, series_by="age", series_shown=["65+"]).series_shown == ["65+"]
    with pytest.raises(ValidationError, match="series_shown"):
        Panel(id="p", query=q, series_shown=["65+"])   # nothing to choose between without series_by


def test_mem_needs_at_least_two_training_seasons():
    # R's mem can't fit thresholds from one season: every MEM fit would fail.
    with pytest.raises(ValidationError, match="seasons"):
        _analytics_cfg({"methods": ["aedseo", "mem"], "mem": {"seasons": 1}})
