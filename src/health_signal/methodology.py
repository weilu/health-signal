"""A deployment's methodology page (spec §9): Markdown per offered language whose placeholders the dashboard's own
settings fill, checked at startup so neither a typo nor a drifting number reaches readers."""
import json
import re
from collections.abc import Callable
from pathlib import Path

from .config import Config
from .datasource import read_table
from .methods import MAX_DIP, MAX_MISSING, METHODS
from .profile import PATHOGENS

TEXT_DIR = Path(__file__).parent / "methodology_text"
# The library text is in named sections, so a deployment can set its own reasoning between them.
_SECTION = re.compile(r"<!-- section: ([a-z_]+) -->")
# Each method's generated tables: MEM sets no waves, and models no denominators, so it has neither of those tables.
BLOCKS = {"aedseo": ("streams", "indicator_models", "phase_patterns", "levels"), "mem": ("streams", "levels")}
_PLACEHOLDER = re.compile(r"\{\{\s*(>\s*)?([a-z_.]+)\s*\}\}")
# Anything in double braces, so a misspelt placeholder is caught rather than shown; maths spans are set apart,
# since LaTeX writes double braces of its own.
_BRACES = re.compile(r"\{\{(.*?)\}\}")
_MATH = re.compile(r"\$\$.*?\$\$|\$[^$\n]+\$")
_FENCE = re.compile(r"`{3,}|~{3,}")
# A dotted name after {{ is a setting's, however it's mistyped (a capital, a hyphen, a missing brace): LaTeX's own
# double braces never hold one.
_DOTTED = re.compile(r"\{\{\s*>?\s*[A-Za-z_][\w-]*\.[^\s{}$]*\s*\}?\}?")


def load_methodology(config: Config, method: str | None = None, data_locations: set[str] | None = None) -> dict[str, dict]:
    """{language: {"markdown", "blocks"}} for one graded method (the default one unless named): values become inline
    markers the browser styles as settings, blocks become fenced markers it draws from `blocks` with its own labels,
    so tables read as the tabs do."""
    method = method or config.analytics.methods[0]
    values = placeholder_values(config, method)
    blocks = block_data(config, method, data_locations)
    directory = _page_dir(config, method)
    pages = {}
    for language in config.site.locales:
        method_text = lambda name: _library_text(method, language, values, name)  # noqa: E731 - only when asked for
        if directory is None:
            markdown = method_text("method")
        else:
            path = directory / f"{language}.md"
            if not path.is_file():
                raise ValueError(f"{directory} has no {path.name} for offered language {language!r}")
            markdown = _fill(path.read_text(encoding="utf-8"), path.name, values, method_text, method)
        pages[language] = {"markdown": markdown, "blocks": blocks}
    return pages


def _page_dir(config: Config, method: str) -> Path | None:
    # A folder per method; a single-method deployment's pages may sit at the top, read as aedseo's.
    root = config.site.methodology_dir
    if root is None:
        return None
    if (Path(root) / method).is_dir():
        return Path(root) / method
    if method == "aedseo" and any(Path(root).glob("*.md")):
        return Path(root)
    return None


def _library_path(method: str, language: str) -> Path:
    # A language the library has no text for reads it in English, as the rest of the interface does.
    path = TEXT_DIR / f"{method}.{language}.md"
    return path if path.is_file() else TEXT_DIR / f"{method}.en.md"


def _sections(method: str, language: str) -> dict[str, str]:
    sections, name = {}, None
    for line in _library_path(method, language).read_text(encoding="utf-8").splitlines():
        marker = _SECTION.fullmatch(line.strip())
        if marker:
            name = marker.group(1)
            sections[name] = []
        elif name is not None:
            sections[name].append(line)
    return {name: "\n".join(lines).strip() + "\n" for name, lines in sections.items()}


def library_sections(language: str, method: str = "aedseo") -> list[str]:
    return list(_sections(method, language))


def _library_text(method: str, language: str, values: dict[str, str], name: str) -> str:
    sections = _sections(method, language)
    text = "\n".join(sections.values()) if name == "method" else sections[name.split(".", 1)[1]]
    return _fill(text, _library_path(method, language).name, values, None, method)


def _fill(text: str, file: str, values: dict[str, str], method_text: Callable[[], str] | None, method: str) -> str:
    lines, fence, display_math = [], None, False
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{file} line {number}"
        # An author showing a placeholder in code means it as written. As in CommonMark, a fence closes only on a run
        # of its own character at least as long, alone on its line, so a shorter or other fence inside is content.
        marker = _FENCE.match(line.lstrip())
        if fence is None and marker:
            fence = marker.group(0)
        elif fence is not None:
            if marker and line.strip() == marker.group(0) and marker.group(0)[0] == fence[0] and len(marker.group(0)) >= len(fence):
                fence = None
        else:
            marker = None
        if fence is not None or marker:
            lines.append(line)
            continue
        if line.strip() == "$$":
            display_math = not display_math
        if display_math or line.strip() == "$$":
            lines.append(_in_maths(line, where, values))
            continue
        block = _PLACEHOLDER.fullmatch(line.strip())
        if block and block.group(1):
            name = block.group(2)
            library = name == "method" or (name.startswith("method.") and name[7:] in library_sections("en", method))
            if not (library or name in BLOCKS[method]) or (library and method_text is None):
                raise ValueError(f"{file} line {number}: unknown placeholder {block.group(0)} for {method}")
            lines.append(method_text(name) if library else f"```hs-block\n{name}\n```")
            continue
        lines.append(_fill_line(line, where, values))
    return "\n".join(lines) + "\n"


def _fill_line(line: str, where: str, values: dict[str, str]) -> str:
    out, last = [], 0
    for math in _MATH.finditer(line):
        out += [_fill_prose(line[last:math.start()], where, values), _in_maths(math.group(0), where, values)]
        last = math.end()
    out.append(_fill_prose(line[last:], where, values))
    return "".join(out)


def _fill_prose(text: str, where: str, values: dict[str, str]) -> str:
    def value(match: re.Match) -> str:
        placeholder = _PLACEHOLDER.fullmatch(match.group(0))
        if placeholder and placeholder.group(1):
            raise ValueError(f"{where}: {match.group(0)} must stand on its own line")
        if placeholder is None or placeholder.group(2) not in values:
            raise ValueError(f"{where}: unknown placeholder {match.group(0)}")
        return values[placeholder.group(2)]
    filled = _BRACES.sub(value, text)
    if "{{" in filled or "}}" in filled:
        raise ValueError(f"{where}: a placeholder is missing a brace")
    return filled


def _in_maths(text: str, where: str, values: dict[str, str]) -> str:
    # KaTeX can't show the marked value, so maths gets the bare one; LaTeX's own double braces stay. A dotted name
    # is a setting's, never LaTeX's, so an unknown one is a typo.
    def bare(match: re.Match) -> str:
        placeholder = _PLACEHOLDER.fullmatch(match.group(0))
        if placeholder is None or placeholder.group(1):
            return match.group(0)
        if placeholder.group(2) not in values:
            if "." in placeholder.group(2):
                raise ValueError(f"{where}: unknown placeholder {match.group(0)}")
            return match.group(0)
        return values[placeholder.group(2)].strip("`").removeprefix("hs:").split("|")[0]
    filled = _PLACEHOLDER.sub(bare, text)
    if leftover := _DOTTED.search(filled):
        raise ValueError(f"{where}: malformed placeholder {leftover.group(0)}")
    return filled


def _value(text) -> str:
    return f"`hs:{text}`"


def _label(key: str) -> str:
    return f"`hs:t:{key}`"


def _graded(configured, recorded: list[str] | None, show=str) -> str:
    """A setting as the served grades were made with it. Where they used another value than the config now says, the
    marker carries both, `hs:<used>|<configured>`, so the page shows the value behind the grades and flags the change."""
    if not recorded or recorded == [str(configured)]:
        return f"`hs:{show(configured)}`"
    return f"`hs:{', '.join(show(v) for v in recorded)}|{show(configured)}`"


def placeholder_values(config: Config, method: str = "aedseo") -> dict[str, str]:
    start = config.surveillance.year_start_week
    used = _recorded(config, method)
    # The surveillance year is aedseo's season, so its tables record it, whichever method's page this is.
    starts = _recorded(config, "aedseo").get("year_start_week")
    values = {
        "surveillance.year_start_week": _graded(start, starts),
        "surveillance.year_end_week": _graded(_end_week(start), starts and [str(_end_week(w)) for w in starts]),
        "analytics.min_seasons": _graded(config.analytics.min_seasons, used.get("min_seasons")),
        "method.build": _value(", ".join(_builds(config, method)) or "—"),
        "phase.max_dip": _value(MAX_DIP),
        "phase.max_missing": _value(MAX_MISSING),
    }
    if method == "aedseo":
        wave_end = config.analytics.aedseo.wave_end
        level = lambda value: f"t:level.{value.replace(' ', '_')}"  # noqa: E731
        values |= {
            "analytics.aedseo.wave_end.steps_with_decrease": _graded(wave_end.steps_with_decrease,
                                                                     used.get("steps_with_decrease")),
            "analytics.aedseo.wave_end.burden_level_decrease": _graded(wave_end.burden_level_decrease,
                                                                       used.get("burden_level_decrease"), level),
        }
    else:
        mem = config.analytics.mem
        season_starts = used.get("season_start_week")
        values |= {"method.seasons": _graded(mem.seasons, used.get("seasons")),
                   "method.season_start_week": _graded(mem.season_start_week, season_starts),
                   "method.season_end_week": _graded(_end_week(mem.season_start_week),
                                                     season_starts and [str(_end_week(w)) for w in season_starts]),
                   # The pathogens it leaves out, as the tabs name them: it assumes one epidemic a season.
                   "method.not_graded": ", ".join(_label(f"targets.{t.id}") for t in config.targets
                                                  if t.id in config.analytics.wave_pathogens)
                                        or _label("methodology.none")}
    values |= {f"method.{key}": _value(_parameter(value)) for key, value in METHODS[method].parameters.items()}
    # Named in the prose, translated, rather than a table: a deployment flags few such qualities, if any.
    censored = {feed: sorted(p.censored_qualities) for feed, p in config.feed_profiles().items() if p.censored_qualities}
    qualities = sorted({q for qs in censored.values() for q in qs})
    values["censored.qualities"] = ", ".join(_label(f"quality.{q}") for q in qualities) or _label("methodology.none")
    values["censored.feeds"] = ", ".join(_label(f"feeds.{f}") for f in censored) or _label("methodology.none")
    return values


def _end_week(start) -> int | str:
    # A calendar year ends in week 52 or, in a long ISO year, 53.
    return int(start) - 1 if int(start) > 1 else "52/53"


def _parameter(value) -> str:
    # A list of levels reads as percentages ("40%, 90%, 97.5%"), the way MEM's papers state them.
    return ", ".join(f"{v * 100:g}%" for v in value) if isinstance(value, list) else str(value)


def _recorded(config: Config, method: str) -> dict[str, list[str]]:
    """Each setting the method's served tables were graded with, as {setting: values}, one per distinct value across
    the feeds, in feed order; empty before any assessment."""
    recorded: dict[str, list[str]] = {}
    for feed in config.data.feeds if config.data else []:
        path = Path(feed.assessments) / "assessed_with.csv" if feed.assessments else None
        if path is None or not path.is_file():
            continue
        rows = read_table(path, ["method", "setting", "value"])
        for setting, value in rows.loc[rows["method"] == method, ["setting", "value"]].itertuples(index=False):
            if str(value) not in recorded.setdefault(setting, []):
                recorded[setting].append(str(value))
    return recorded


def _builds(config: Config, method: str) -> list[str]:
    # Each feed's tables record the build that graded them; feeds assessed by different builds show them all.
    builds = []
    for feed in config.data.feeds if config.data else []:
        path = Path(feed.assessments) / "assessed_with.csv" if feed.assessments else None
        if path is None or not path.is_file():
            continue
        rows = read_table(path, ["method", "setting", "value"])
        mine = rows.loc[(rows["setting"] == "package_version") & (rows["method"] == method), "value"]
        builds += [v for v in mine if v not in builds]
    return builds


def block_data(config: Config, method: str = "aedseo", data_locations: set[str] | None = None) -> dict:
    options = config.filters.location.options if config.filters.location else []
    # Without a location filter the data hold one location; without streams too, it's only in the data.
    locations = ([o.value for o in options] or sorted({e.location for e in config.analytics.phase_streams})
                 or sorted(data_locations or ()))
    entries = {(e.pathogen, e.location): e for e in config.analytics.phase_streams if e.method == method}

    def streams(target: str, location: str) -> dict | None:
        entry = entries.get((target, location))
        if entry is None:
            return None
        return {role: dict(zip(("page", "panel"), ref.split("/", 1))) for role, ref in entry.streams.items()}

    profiles = config.feed_profiles()
    rules = []
    for profile in profiles.values():
        if profile.count_units:
            rules.append({"kind": "count", "units": sorted(profile.count_units)})
        rules += [{"kind": "rate", "indicator": d.rate, "unit": d.unit, "denominator": d.denominator, "per": d.per}
                  for d in profile.denominators]
    rules.append({"kind": "constant"})
    unique = list({json.dumps(r, sort_keys=True): r for r in rules}.values())
    pathogens = [t for t in config.targets if t.id in PATHOGENS and any(page.panels for page in t.pages)
                 and (METHODS[method].waves or t.id not in config.analytics.wave_pathogens)]
    streams_rows = [{"target": t.id, "location": location, "streams": streams(t.id, location)}
                    for t in pathogens for location in locations]
    if method != "aedseo":
        return {"streams": streams_rows, "levels": {"method": method}}
    return {
        "streams": streams_rows,
        "phase_patterns": [{"target": t.id, "pattern": "waves" if t.id in config.analytics.wave_pathogens else "season"}
                           for t in pathogens],
        "indicator_models": unique,
        "levels": {"method": method},
    }
