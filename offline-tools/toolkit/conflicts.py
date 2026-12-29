"""Three-way merge of INI settings without selecting a winner on divergent edits."""

from configparser import ConfigParser
from io import StringIO


def parse(text):
    cfg = ConfigParser(interpolation=None)
    cfg.optionxform = str
    cfg.read_string(text)
    if cfg.defaults() or any(not cfg[s] for s in cfg.sections()):
        raise ValueError("Use nonempty named sections without defaults")
    return {(s, k): v for s in cfg.sections() for k, v in cfg[s].items()}


def resolve(base: str, ours: str, theirs: str) -> dict:
    """Resolve independent INI field edits and report conflicting locations."""
    base_map, left_map, right_map = map(parse, (base, ours, theirs))
    result = ConfigParser(interpolation=None)
    result.optionxform = str
    conflicts = []
    for key in sorted(base_map.keys() | left_map.keys() | right_map.keys()):
        old, left, right = base_map.get(key), left_map.get(key), right_map.get(key)
        section, field = key
        if left == right or right == old:
            value = left
        elif left == old:
            value = right
        else:
            conflicts.append({"section": section, "key": field})
            continue
        if value is not None:
            if not result.has_section(section):
                result.add_section(section)
            result.set(section, field, value)
    buf = StringIO()
    result.write(buf)
    if not conflicts and parse(buf.getvalue()) != {
        (s, k): v for s in result.sections() for k, v in result[s].items()
    }:
        raise ValueError("Merged settings cannot round-trip")
    return {"conflicts": conflicts, "merged": None if conflicts else buf.getvalue()}
