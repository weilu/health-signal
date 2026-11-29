import json

import pytest
from fastapi.testclient import TestClient

from health_signal import create_app, load_config
from health_signal.config import Config, Page, Target
from health_signal.methodology import block_data, library_sections, load_methodology, placeholder_values
from analytics_support import erviss_rows, write_feed
from auth_stubs import AllowAll, DenyAll

_GR = {"extends": "erviss", "units": ["per_1000_admissions"],
       "denominators": [{"rate": "SARIrate", "unit": "per_1000_admissions", "denominator": "hospitaladmissions",
                         "per": 1000}]}


def _config(tmp_path, pages=None, locales=("en",), feeds=1, analytics=None, extension=None):
    site = {"title": "T", "default_locale": "en", "locales": list(locales)}
    if pages is not None:
        directory = tmp_path / "methodology"
        directory.mkdir(exist_ok=True)
        for lang, text in pages.items():
            (directory / f"{lang}.md").write_text(text, encoding="utf-8")
        site["methodology_dir"] = str(directory)
    feed = write_feed(tmp_path / "c", "")
    feed_list = [{"id": f"clinical{i or ''}", "profile": "erviss_gr", "dir": str(feed),
                  "assessments": str(tmp_path / f"a{i}")} for i in range(feeds)]
    for f in feed_list:
        (tmp_path / f["assessments"].rsplit("/", 1)[1]).mkdir(exist_ok=True)
    (tmp_path / "phase.csv").write_text("location,pathogen,period,method,phase\n", encoding="utf-8")
    (tmp_path / "s.csv").write_text("location,pathogen,method,role,feed,series\n", encoding="utf-8")
    return Config.model_validate({
        "schema_version": "1", "site": site, "profiles": {"erviss_gr": {**_GR, **(extension or {})}},
        "surveillance": {"year_start_week": 21},
        "filters": {"location": {"default": "Greece", "options": [{"value": "Greece"}, {"value": "Attica"}]}},
        "data": {"feeds": feed_list, "phases": str(tmp_path / "phase.csv"), "phase_streams": str(tmp_path / "s.csv")},
        "targets": [{"id": "Influenza", "pages": [{"id": "clinical", "panels": [
            {"id": "ili", "query": {"feed": "clinical", "indicator": "ILIconsultationrate",
                                    "dimensions": {"survtype": "primary care syndromic", "age": "total"}}},
            {"id": "sari", "query": {"feed": "clinical", "indicator": "SARIrate",
                                     "dimensions": {"survtype": "SARI syndromic", "age": "total"}}}]}]}],
        "analytics": {"phase_streams": [{"pathogen": "Influenza", "location": "Greece",
                                         "streams": {"cases": "clinical/ili", "admissions": "clinical/sari"}}],
                      **(analytics or {})}})


def _page(tmp_path, text, **options):
    return load_methodology(_config(tmp_path, {"en": text}, **options))["en"]


def test_values_substitute_as_marked_values(tmp_path):
    md = _page(tmp_path, "Week {{surveillance.year_start_week}}, ending at {{analytics.aedseo.wave_end.burden_level_decrease}}",
               analytics={"aedseo": {"wave_end": {"burden_level_decrease": "medium"}}})["markdown"]
    assert "Week `hs:21`" in md and "`hs:t:level.medium`" in md


def test_values_substitute_inside_table_cells(tmp_path):
    md = _page(tmp_path, "| setting | value |\n|---|---|\n| start | {{surveillance.year_start_week}} |\n")["markdown"]
    assert "| start | `hs:21` |" in md


def test_blocks_become_fenced_markers_with_their_data(tmp_path):
    page = _page(tmp_path, "Streams:\n\n{{> streams}}\n")
    assert "```hs-block\nstreams\n```" in page["markdown"]
    rows = {(r["target"], r["location"]): r["streams"] for r in page["blocks"]["streams"]}
    assert rows[("Influenza", "Greece")] == {"cases": {"page": "clinical", "panel": "ili"},
                                             "admissions": {"page": "clinical", "panel": "sari"}}
    assert rows[("Influenza", "Attica")] is None


def test_a_block_must_stand_on_its_own_line(tmp_path):
    with pytest.raises(ValueError, match=r"en\.md line 1.*streams"):
        _page(tmp_path, "See {{> streams}} here")


def test_the_method_block_inlines_the_library_text(tmp_path):
    md = _page(tmp_path, "# Ours\n\n{{> method}}\n")["markdown"]
    assert "# Ours" in md and "## " in md and "{{" not in md


def test_without_a_methodology_dir_the_page_is_the_library_text(tmp_path):
    md = load_methodology(_config(tmp_path))["en"]["markdown"]
    assert md.startswith("#") and "{{" not in md


def test_a_language_without_library_text_falls_back_to_english(tmp_path):
    pages = load_methodology(_config(tmp_path, {"en": "{{> method}}", "fr": "{{> method}}"}, locales=("en", "fr")))
    assert pages["fr"]["markdown"] == pages["en"]["markdown"]


def test_an_unknown_placeholder_stops_startup_naming_it(tmp_path):
    with pytest.raises(ValueError, match=r"el\.md.*surveilance\.year_start_week"):
        load_methodology(_config(tmp_path, {"en": "ok", "el": "{{surveilance.year_start_week}}"}, locales=("en", "el")))


def test_a_missing_file_for_an_offered_language_stops_startup(tmp_path):
    with pytest.raises(ValueError, match="el.md"):
        load_methodology(_config(tmp_path, {"en": "ok"}, locales=("en", "el")))


def test_indicator_models_are_rules_from_the_profiles(tmp_path):
    rules = _page(tmp_path, "x", feeds=2)["blocks"]["indicator_models"]
    assert {"kind": "rate", "indicator": "SARIrate", "unit": "per_1000_admissions", "denominator": "hospitaladmissions",
            "per": 1000} in rules
    assert {"kind": "count", "units": ["count"]} in rules
    assert rules[-1] == {"kind": "constant"} and len(rules) == len({str(r) for r in rules})   # merged once


def test_the_build_is_read_from_each_feeds_settings(tmp_path):
    cfg = _config(tmp_path, {"en": "Built with {{method.build}}"}, feeds=2)
    for i, version in enumerate(["1.2.0.9000+de5c15e", "1.1.0"]):
        (tmp_path / f"a{i}" / "assessed_with.csv").write_text(
            f"method,setting,value\naedseo,package_version,{version}\n", encoding="utf-8")
    md = load_methodology(cfg)["en"]["markdown"]
    assert "1.2.0.9000+de5c15e" in md and "1.1.0" in md


def test_the_build_is_a_dash_before_any_assessment(tmp_path):
    assert "`hs:—`" in _page(tmp_path, "{{method.build}}")["markdown"]


def _client(cfg, auth=None):
    return TestClient(create_app(cfg, auth_provider=auth or AllowAll()))


def test_it_serves_the_page_and_its_blocks(tmp_path):
    body = _client(_config(tmp_path, {"en": "Week {{surveillance.year_start_week}}"})).get("/api/methodology/aedseo/en").json()
    assert "`hs:21`" in body["markdown"] and "streams" in body["blocks"]


def test_a_target_with_no_panels_stays_out_of_the_pathogen_tables(tmp_path):
    config = _config(tmp_path)
    config.targets.append(Target(id="AMR", pages=[Page(id="overview")]))
    blocks = block_data(config)
    assert {r["target"] for r in blocks["streams"]} == {r["target"] for r in blocks["phase_patterns"]} == {"Influenza"}


def test_the_methodology_is_behind_login(tmp_path):
    assert _client(_config(tmp_path), DenyAll()).get("/api/methodology/aedseo/en").status_code == 401


def test_a_language_not_offered_is_not_found(tmp_path):
    assert _client(_config(tmp_path)).get("/api/methodology/aedseo/fr").status_code == 404


def test_methodology_dir_is_not_sent_to_the_browser(tmp_path):
    assert "methodology_dir" not in json.dumps(_config(tmp_path, {"en": "x"}).client_config())


def test_the_library_text_loads_for_each_language_it_ships(tmp_path):
    pages = load_methodology(_config(tmp_path, locales=("en", "el")))
    for language in ("en", "el"):
        md = pages[language]["markdown"]
        assert "```hs-block\nindicator_models\n```" in md and "```hs-block\nlevels\n```" in md
    assert pages["el"]["markdown"] != pages["en"]["markdown"]


@pytest.mark.parametrize("method", ["aedseo", "mem"])
def test_the_greece_example_methodology_loads_for_each_method_in_every_language(method):
    # The example grades with both: its page is shared, and each method's part fills the slot.
    pages = load_methodology(load_config("examples/greece.dashboard.yaml"), method)
    for language, heading in [("en", "### Overview"), ("el", "### Επισκόπηση")]:
        md = pages[language]["markdown"]
        assert "```hs-block\nstreams\n```" in md and heading in md


@pytest.mark.parametrize("typo", ["{{Analytics.min_seasons}}", "{{analytics.min_season2}}", "{{analytics.min-seasons}}",
                                  "{{analytics.min_seasons}"])
def test_any_malformed_placeholder_stops_startup_rather_than_reach_readers(tmp_path, typo):
    with pytest.raises(ValueError, match=r"en\.md line 1"):
        _page(tmp_path, f"At least {typo} seasons.")


def test_placeholders_in_a_fenced_block_are_left_as_written(tmp_path):
    # An author showing how to write one, not asking for one.
    source = "```\n{{> streams}}\n{{analytics.min_seasons}}\n```\n"
    assert _page(tmp_path, source)["markdown"] == source


def test_a_value_in_maths_is_the_bare_value_and_latex_braces_are_left(tmp_path):
    md = _page(tmp_path, "Window $k = {{method.window_weeks}}$, and $x^{{n}}$.\n\n$$\n\\frac{{a}}{b}\n$$\n")["markdown"]
    assert "$k = 5$" in md and "$x^{{n}}$" in md and "\\frac{{a}}{b}" in md


def test_a_method_section_inlines_only_that_section(tmp_path):
    # So a deployment can put its own reasoning where it belongs, e.g. its stream choices inside the seasons section.
    md = _page(tmp_path, "{{> method.trend}}\n\nOur note.\n")["markdown"]
    assert md.lstrip().startswith("## Trend") and "## Status" not in md and "Our note." in md


def test_an_unknown_method_section_stops_startup(tmp_path):
    with pytest.raises(ValueError, match=r"en\.md line 1.*method\.trends"):
        _page(tmp_path, "{{> method.trends}}")


def test_the_library_text_has_the_same_sections_in_every_language():
    assert library_sections("en") == library_sections("el") and "overview" in library_sections("en")


def test_censored_values_are_named_inline_from_the_profiles(tmp_path):
    cfg = _config(tmp_path, {"en": "Values {{censored.qualities}} in {{censored.feeds}}"},
                  extension={"qualities": ["beLOD"], "censored_qualities": ["beLOD"]})
    md = load_methodology(cfg)["en"]["markdown"]
    assert "`hs:t:quality.beLOD`" in md and "`hs:t:feeds.clinical`" in md


def test_without_censored_values_the_sentence_says_none(tmp_path):
    md = _page(tmp_path, "Values {{censored.qualities}} in {{censored.feeds}}")["markdown"]
    assert md.count("`hs:t:methodology.none`") == 2


_BOTH = {"methods": ["aedseo", "mem"]}


def test_each_graded_method_has_its_page(tmp_path):
    cfg = _config(tmp_path, analytics=_BOTH)
    aedseo, mem = load_methodology(cfg, "aedseo")["en"], load_methodology(cfg, "mem")["en"]
    assert "Moving Epidemic Method" in mem["markdown"] and "Moving Epidemic Method" not in aedseo["markdown"]
    assert set(mem["blocks"]) == {"streams", "levels", "selected_method"} and mem["blocks"]["levels"] == {"method": "mem"}


_SHARED = "## About\n\nShared.\n\n## Part 1\n\n{{> current_activity}}\n\n## Part 2\n\nPrediction.\n\n## References\n\n{{> references}}\n"


def test_current_activity_is_the_selected_method_s_text_one_level_down_after_a_line_naming_it(tmp_path):
    cfg = _config(tmp_path, {"en": _SHARED}, analytics=_BOTH)
    aedseo, mem = load_methodology(cfg, "aedseo")["en"], load_methodology(cfg, "mem")["en"]
    assert "Shared." in aedseo["markdown"] and "Shared." in mem["markdown"]
    assert "### Overview" in aedseo["markdown"] and "### Status: epidemic and intensity levels" in mem["markdown"]
    note = "```hs-block\nselected_method\n```"
    assert aedseo["markdown"].index("## Part 1") < aedseo["markdown"].index(note) < aedseo["markdown"].index("### Overview")
    assert aedseo["blocks"]["selected_method"] == {"method": "aedseo"} and mem["blocks"]["selected_method"] == {"method": "mem"}
    # The library's own references join the page's one list rather than heading a list of their own.
    assert aedseo["markdown"].count("References") == 1


def test_a_method_folder_holds_the_deployment_s_own_current_activity_for_it(tmp_path):
    cfg = _config(tmp_path, {"en": _SHARED}, analytics=_BOTH)
    (tmp_path / "methodology" / "mem").mkdir()
    (tmp_path / "methodology" / "mem" / "en.md").write_text(
        "## Ours\n\n{{method.seasons}} seasons from W{{method.season_start_week}}.\n\n{{> method.status}}\n", encoding="utf-8")
    mem = load_methodology(cfg, "mem")["en"]["markdown"]
    assert "### Ours\n\n`hs:5` seasons from W`hs:40`." in mem and "### Status: epidemic and intensity levels" in mem
    assert "### Overview" in load_methodology(cfg, "aedseo")["en"]["markdown"]   # no folder: the library's text


def test_citations_are_numbered_once_across_the_page_in_order_of_first_use(tmp_path):
    cfg = _config(tmp_path, {"en": "Growth [@wallinga2007].\n\n{{> current_activity}}\n\n## References\n\n{{> references}}\n"})
    md = load_methodology(cfg, "aedseo")["en"]["markdown"]
    assert "Growth [1]." in md and "[@" not in md
    listed = [line for line in md.splitlines() if line[:3] in {f"{n}. " for n in range(1, 10)}]
    assert listed[0].startswith("1. Wallinga J.") and len(listed) == 4   # each cited source once
    assert "Vega" not in md   # MEM's sources aren't cited on aedseo's page


def test_a_deployment_adds_its_own_sources_and_each_language_its_wording(tmp_path):
    cfg = _config(tmp_path, {"en": "See [@ours; @ssi2024].\n\n{{> references}}\n", "el": "Βλ. [@ours].\n\n{{> references}}\n"},
                  locales=("en", "el"))
    (tmp_path / "methodology" / "references.yaml").write_text("ours: {en: Our note., el: Το σημείωμά μας.}\n", encoding="utf-8")
    pages = load_methodology(cfg)
    assert "See [1, 2]." in pages["en"]["markdown"] and "1. Our note.\n2. Statens Serum Institut" in pages["en"]["markdown"]
    assert "1. Το σημείωμά μας." in pages["el"]["markdown"]


def test_an_unknown_source_stops_startup_naming_its_line(tmp_path):
    with pytest.raises(ValueError, match=r"en\.md line 2: unknown source \[@nobody\]"):
        _page(tmp_path, "Intro.\nSee [@nobody].\n")


def test_a_deployment_source_can_t_reuse_a_library_key(tmp_path):
    cfg = _config(tmp_path, {"en": "ok"})
    (tmp_path / "methodology" / "references.yaml").write_text("ssi2024: Ours.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ssi2024"):
        load_methodology(cfg)


def test_the_library_page_alone_ends_with_its_numbered_sources(tmp_path):
    md = load_methodology(_config(tmp_path, analytics=_BOTH), "mem")["en"]["markdown"]
    assert "(MEM) [1, 2]" in md and "## References" in md and "1. Vega T" in md and "[@" not in md


def test_a_mem_page_cant_use_aedseos_wave_and_denominator_tables(tmp_path):
    cfg = _config(tmp_path, {"en": "{{> current_activity}}\n"}, analytics=_BOTH)
    (tmp_path / "methodology" / "mem").mkdir()
    (tmp_path / "methodology" / "mem" / "en.md").write_text("{{> phase_patterns}}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="phase_patterns"):
        load_methodology(cfg, "mem")


def test_the_api_serves_the_selected_methods_page(tmp_path):
    client = _client(_config(tmp_path, analytics=_BOTH))
    assert "Moving Epidemic Method" in client.get("/api/methodology/mem/en").json()["markdown"]
    assert "Moving Epidemic Method" not in client.get("/api/methodology/aedseo/en").json()["markdown"]
    assert client.get("/api/methodology/nope/en").status_code == 404


def test_mems_library_text_loads_in_each_language_it_ships(tmp_path):
    pages = load_methodology(_config(tmp_path, locales=("en", "el"), analytics=_BOTH), "mem")
    assert library_sections("en", "mem") == library_sections("el", "mem")
    assert "```hs-block\nlevels\n```" in pages["el"]["markdown"] and pages["el"]["markdown"] != pages["en"]["markdown"]


def test_mems_streams_are_its_own_entries_and_leave_out_pathogens_in_waves(tmp_path):
    analytics = {**_BOTH, "phase_streams": [
        {"pathogen": "Influenza", "location": "Greece", "streams": {"cases": "clinical/sari", "admissions": "clinical/ili"}},
        {"pathogen": "Influenza", "location": "Greece", "method": "mem",
         "streams": {"cases": "clinical/ili", "admissions": "clinical/sari"}}]}
    cfg = _config(tmp_path, analytics=analytics)
    mem, aedseo = block_data(cfg, "mem")["streams"], block_data(cfg, "aedseo")["streams"]
    greece = lambda rows: next(r for r in rows if r["location"] == "Greece")["streams"]   # noqa: E731
    assert greece(mem)["cases"] == {"page": "clinical", "panel": "ili"}
    assert greece(aedseo)["cases"] == {"page": "clinical", "panel": "sari"}


def test_the_mem_page_names_the_pathogens_it_doesnt_grade(tmp_path):
    cfg = _config(tmp_path, analytics={**_BOTH, "wave_pathogens": ["SARS-CoV-2"]})
    cfg = cfg.model_copy(update={"targets": [*cfg.targets, Target(id="SARS-CoV-2", pages=[Page(id="o")])]})
    assert "`hs:t:targets.SARS-CoV-2`" in load_methodology(cfg, "mem")["en"]["markdown"]


@pytest.mark.parametrize("source", ["~~~\n{{unknown}}\n~~~\n", "````\n```\n{{unknown}}\n```\n````\n"])
def test_placeholders_in_tilde_and_longer_fences_are_left_as_written(tmp_path, source):
    assert _page(tmp_path, source)["markdown"] == source


@pytest.mark.parametrize("source", ["$k = {{method.windw_weeks}}$", "$$\nk = {{method.windw_weeks}}\n$$"])
def test_an_unknown_setting_in_maths_stops_startup_naming_its_line(tmp_path, source):
    with pytest.raises(ValueError, match=r"en\.md line \d: unknown placeholder \{\{method\.windw_weeks\}\}"):
        _page(tmp_path, source)


@pytest.mark.parametrize("source", ["$k = {{Method.window_weeks}}$", "$k = {{method.window_weeks}$",
                                    "$$\nk = {{ method.window-weeks }}\n$$"])
def test_a_malformed_setting_in_maths_stops_startup_naming_its_line(tmp_path, source):
    with pytest.raises(ValueError, match=r"en\.md line \d: "):
        _page(tmp_path, source)


def test_a_calendar_year_ends_in_week_52_or_53(tmp_path):
    config = _config(tmp_path)
    config.surveillance.year_start_week = 1
    assert placeholder_values(config)["surveillance.year_end_week"] == "`hs:52/53`"


def test_without_a_location_filter_or_streams_the_tables_use_the_data_s_location(tmp_path):
    config = _config(tmp_path)
    config.filters.location = None
    config.analytics.phase_streams = []
    rows = block_data(config, data_locations={"Greece"})["streams"]
    assert [(r["target"], r["location"], r["streams"]) for r in rows] == [("Influenza", "Greece", None)]


def test_a_pathogen_with_no_panels_stays_out_of_the_pathogen_tables(tmp_path):
    config = _config(tmp_path)
    config.targets.append(Target(id="RSV", pages=[Page(id="overview")]))
    blocks = block_data(config)
    assert {r["target"] for r in blocks["streams"]} == {r["target"] for r in blocks["phase_patterns"]} == {"Influenza"}


def test_the_app_gives_the_tables_its_data_s_location_when_nothing_else_names_one(tmp_path):
    config = _config(tmp_path)
    config.filters.location = None
    config.analytics.phase_streams = []
    write_feed(tmp_path / "c", erviss_rows("Greece", "ILIconsultationrate", "per_100k", [1.0],
                                          survtype="primary care syndromic"))
    rows = _client(config).get("/api/methodology/aedseo/en").json()["blocks"]["streams"]
    assert [(r["location"], r["streams"]) for r in rows] == [("Greece", None)]


def _graded_with(tmp_path, folder, **settings):
    rows = "".join(f"aedseo,{name},{value}\n" for name, value in settings.items())
    (tmp_path / folder / "assessed_with.csv").write_text("method,setting,value\n" + rows, encoding="utf-8")


def test_a_setting_the_grades_were_made_with_is_shown_with_the_config_s_beside_it(tmp_path):
    config = _config(tmp_path)
    other = "medium" if config.analytics.aedseo.wave_end.burden_level_decrease != "medium" else "low"
    _graded_with(tmp_path, "a0", min_seasons=2, year_start_week=1, burden_level_decrease=other,
                 steps_with_decrease=config.analytics.aedseo.wave_end.steps_with_decrease)
    values = placeholder_values(config)
    assert values["analytics.min_seasons"] == f"`hs:2¦{config.analytics.min_seasons}`"
    assert values["surveillance.year_start_week"] == "`hs:1¦21`"
    assert values["surveillance.year_end_week"] == "`hs:52/53¦20`"
    level = config.analytics.aedseo.wave_end.burden_level_decrease.replace(" ", "_")
    assert values["analytics.aedseo.wave_end.burden_level_decrease"] == f"`hs:t:level.{other}¦t:level.{level}`"
    assert values["analytics.aedseo.wave_end.steps_with_decrease"] == (
        f"`hs:{config.analytics.aedseo.wave_end.steps_with_decrease}`")


def test_feeds_graded_with_different_settings_show_each(tmp_path):
    config = _config(tmp_path, feeds=2)
    _graded_with(tmp_path, "a0", min_seasons=2)
    _graded_with(tmp_path, "a1", min_seasons=4)
    assert placeholder_values(config)["analytics.min_seasons"] == f"`hs:2, 4¦{config.analytics.min_seasons}`"


def test_maths_shows_the_value_the_grades_used(tmp_path):
    config = _config(tmp_path, {"en": "Seasons $n = {{analytics.min_seasons}}$.\n"})
    _graded_with(tmp_path, "a0", min_seasons=2)
    assert "$n = 2$" in load_methodology(config)["en"]["markdown"]


def test_mem_s_page_shows_the_season_window_and_seasons_its_grades_used(tmp_path):
    config = _config(tmp_path, analytics=_BOTH)
    mem = config.analytics.mem
    start = 30 if mem.season_start_week != 30 else 40
    (tmp_path / "a0" / "assessed_with.csv").write_text(
        f"method,setting,value\nmem,seasons,{mem.seasons + 1}\nmem,season_start_week,{start}\n", encoding="utf-8")
    values = placeholder_values(config, "mem")
    assert values["method.seasons"] == f"`hs:{mem.seasons + 1}¦{mem.seasons}`"
    assert values["method.season_start_week"] == f"`hs:{start}¦{mem.season_start_week}`"
    assert values["method.season_end_week"].startswith(f"`hs:{start - 1}¦")


def test_a_heading_can_name_the_selected_method_as_plain_text(tmp_path):
    cfg = _config(tmp_path, {"en": "## Current activity ({{method.name}})\n\n{{> current_activity}}\n"}, analytics=_BOTH)
    assert load_methodology(cfg, "mem")["en"]["markdown"].startswith("## Current activity (MEM)\n")
    assert load_methodology(cfg, "aedseo")["en"]["markdown"].startswith("## Current activity (aedseo)\n")


def test_a_changed_setting_in_a_table_cell_keeps_the_row_whole(tmp_path):
    # A table cell can't hold a bare "|", even in code: the two values are set apart by "¦".
    config = _config(tmp_path, {"en": "| setting | value |\n|---|---|\n| seasons | {{analytics.min_seasons}} |\n"})
    _graded_with(tmp_path, "a0", min_seasons=2)
    row = load_methodology(config)["en"]["markdown"].splitlines()[2]
    assert row == f"| seasons | `hs:2¦{config.analytics.min_seasons}` |"


def test_a_source_in_the_page_s_language_alone_needs_no_english(tmp_path):
    # The English page doesn't cite it, so only Greek is ever asked for.
    cfg = _config(tmp_path, {"en": "No sources.\n", "el": "Βλ. [@ours].\n\n{{> references}}\n"}, locales=("en", "el"))
    (tmp_path / "methodology" / "references.yaml").write_text("ours: {el: Το σημείωμά μας.}\n", encoding="utf-8")
    assert "1. Το σημείωμά μας." in load_methodology(cfg)["el"]["markdown"]
