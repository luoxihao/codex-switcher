"""TOML reading and comment-preserving targeted editing (Python 3.8+ stdlib)."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from .errors import write_text_atomic

try:
    import tomllib as _tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - exercised on Python 3.8-3.10
    _tomllib = None


_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_KEY_VAL_RE = re.compile(r'^\s*([A-Za-z0-9_.-]+|"[^"]+"|\'[^\']+\')\s*=\s*(.*)$')


def _strip_comment(raw: str) -> str:
    """Strip trailing `# ...` comment outside quotes."""
    in_quote: Optional[str] = None
    escaped = False
    for idx, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if in_quote == '"' and ch == "\\":
            escaped = True
            continue
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
        elif ch == "#":
            return raw[:idx].rstrip()
    return raw.rstrip()


_TOML_UNESCAPE_MAP = {
    "\\": "\\",
    '"': '"',
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}
_TOML_UNESCAPE_RE = re.compile(r'\\([\\"/bfnrt])')


def _unescape_basic_string(inner: str) -> str:
    return _TOML_UNESCAPE_RE.sub(lambda m: _TOML_UNESCAPE_MAP[m.group(1)], inner)


def _split_top_level_csv(inner: str) -> List[str]:
    """Split comma-separated items inside `{ ... }` or `[ ... ]`, respecting quotes and nesting."""
    parts: List[str] = []
    cur: List[str] = []
    in_quote: Optional[str] = None
    escaped = False
    depth = 0
    for ch in inner:
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if in_quote == '"' and ch == "\\":
            cur.append(ch)
            escaped = True
            continue
        if in_quote:
            cur.append(ch)
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
            cur.append(ch)
        elif ch in ("{", "["):
            depth += 1
            cur.append(ch)
        elif ch in ("}", "]"):
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == "," and depth == 0:
            item = "".join(cur).strip()
            if item:
                parts.append(item)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_inline_table(val: str) -> Dict[str, Any]:
    inner = val[1:-1].strip()
    if not inner:
        return {}
    result: Dict[str, Any] = {}
    for entry in _split_top_level_csv(inner):
        mkv = _KEY_VAL_RE.match(entry)
        if not mkv:
            continue
        raw_key = mkv.group(1).strip()
        value = _parse_scalar(mkv.group(2))
        if "." in raw_key and raw_key[0] not in ('"', "'"):
            keys = [_unquote_key(p) for p in _split_section_path(raw_key)]
            target = result
            for part in keys[:-1]:
                nxt = target.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    target[part] = nxt
                target = nxt
            target[keys[-1]] = value
        else:
            result[_unquote_key(raw_key)] = value
    return result


def _parse_inline_array(val: str) -> List[Any]:
    inner = val[1:-1].strip()
    if not inner:
        return []
    return [_parse_scalar(item) for item in _split_top_level_csv(inner)]


def _parse_scalar(raw: str) -> Any:
    val = _strip_comment(raw).strip()
    if len(val) >= 2 and val[0] == "{" and val[-1] == "}":
        return _parse_inline_table(val)
    if len(val) >= 2 and val[0] == "[" and val[-1] == "]":
        return _parse_inline_array(val)
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return _unescape_basic_string(val[1:-1])
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1]
    lower = val.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if re.match(r"^[+-]?\d+$", val):
        try:
            return int(val)
        except ValueError:
            return val
    if re.match(r"^[+-]?\d+\.\d+$", val):
        try:
            return float(val)
        except ValueError:
            return val
    return val


def _split_section_path(header: str) -> List[str]:
    parts: List[str] = []
    cur = []
    in_quote: Optional[str] = None
    escaped = False
    for ch in header.strip():
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if in_quote == '"' and ch == "\\":
            escaped = True
            continue
        if in_quote:
            if ch == in_quote:
                in_quote = None
            else:
                cur.append(ch)
            continue
        if ch in ('"', "'"):
            in_quote = ch
        elif ch == ".":
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur or parts:
        parts.append("".join(cur).strip())
    return [p for p in parts if p]


def _unquote_key(key: str) -> str:
    k = key.strip()
    if len(k) >= 2 and k[0] == k[-1] and k[0] in ('"', "'"):
        return k[1:-1]
    return k


def _parse_toml_fallback(text: str) -> Dict[str, Any]:
    """Minimal TOML table/scalar parser for Python 3.8-3.10."""
    root: Dict[str, Any] = {}
    current = root
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        msec = _SECTION_RE.match(line)
        if msec:
            header = msec.group(1).strip()
            if header.startswith("[") and header.endswith("]"):
                continue  # skip array-of-tables headers for scalar lookups
            current = root
            for part in _split_section_path(header):
                nxt = current.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    current[part] = nxt
                current = nxt
            continue
        mkv = _KEY_VAL_RE.match(line)
        if mkv:
            raw_key = mkv.group(1).strip()
            value = _parse_scalar(mkv.group(2))
            if "." in raw_key and raw_key[0] not in ('"', "'"):
                keys = [_unquote_key(p) for p in _split_section_path(raw_key)]
                target = current
                for part in keys[:-1]:
                    nxt = target.get(part)
                    if not isinstance(nxt, dict):
                        nxt = {}
                        target[part] = nxt
                    target = nxt
                target[keys[-1]] = value
            else:
                current[_unquote_key(raw_key)] = value
    return root


def load_toml(path: Union[str, Path]) -> Dict[str, Any]:
    """Parse a TOML file, returning an empty dict if missing or unreadable."""
    p = Path(path)
    if not p.is_file():
        return {}
    text = p.read_text(encoding="utf-8", errors="replace")
    return parse_toml(text)


def parse_toml(text: str) -> Dict[str, Any]:
    if _tomllib is not None:
        try:
            return _tomllib.loads(text)
        except Exception:
            return _parse_toml_fallback(text)
    return _parse_toml_fallback(text)


def _find_nested(data: Any, key: str) -> Optional[str]:
    """Look up `key` at top level first, then recursively in tables."""
    if not isinstance(data, dict):
        return None
    if key in data and isinstance(data[key], (str, int, float, bool)):
        return str(data[key])
    for v in data.values():
        if isinstance(v, dict):
            found = _find_nested(v, key)
            if found is not None:
                return found
    return None


def get_toml_string(path: Union[str, Path], key: str, section: Optional[str] = None) -> str:
    """Get a string config value from TOML; checks top-level then nested provider tables."""
    data = load_toml(path)
    if section:
        node: Any = data
        for part in _split_section_path(section):
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict) and key in node and node[key] is not None:
            return str(node[key])
        return ""
    val = data.get(key)
    if isinstance(val, (str, int, float, bool)):
        return str(val)
    # Fallback to active model_provider table, then any nested table (matches legacy toml_value).
    provider = data.get("model_provider")
    providers = data.get("model_providers")
    if isinstance(provider, str) and isinstance(providers, dict):
        table = providers.get(provider)
        if isinstance(table, dict) and key in table and isinstance(table[key], (str, int, float, bool)):
            return str(table[key])
    found = _find_nested(data, key)
    return found if found is not None else ""


def quote_toml_string(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def set_top_level_string(path: Union[str, Path], key: str, value: str) -> None:
    """Update or insert a top-level string key while preserving comments and formatting."""
    target = Path(path)
    text = target.read_text(encoding="utf-8") if target.is_file() else ""
    lines = text.splitlines(keepends=True)
    new_line = f"{key} = {quote_toml_string(value)}\n"
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")

    replaced = False
    out: List[str] = []
    in_section = False
    for line in lines:
        if not in_section and _SECTION_RE.match(line):
            if not replaced:
                out.append(new_line)
                replaced = True
            in_section = True
        if not in_section and not replaced and pattern.match(line):
            out.append(new_line)
            replaced = True
            continue
        out.append(line)

    if not replaced:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        out.insert(0, new_line)

    write_text_atomic(target, "".join(out))


def split_sections(text: str) -> Tuple[List[str], List[Tuple[str, List[str]]]]:
    header: List[str] = []
    sections: List[Tuple[str, List[str]]] = []
    cur_name: Optional[str] = None
    cur_lines: List[str] = []
    for line in text.splitlines(keepends=True):
        m = _SECTION_RE.match(line)
        if m:
            if cur_name is None:
                header = cur_lines
            else:
                sections.append((cur_name.strip(), cur_lines))
            cur_name = m.group(1)
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_name is None:
        header = cur_lines
    else:
        sections.append((cur_name.strip(), cur_lines))
    return header, sections


def get_provider_headers(path: Union[str, Path]) -> Dict[str, str]:
    """Read string headers from `[model_providers.<active>.http_headers]`."""
    data = load_toml(path)
    providers = data.get("model_providers")
    if not isinstance(providers, dict):
        return {}
    active = data.get("model_provider")
    table = providers.get(active) if isinstance(active, str) else None
    if not isinstance(table, dict):
        for candidate in providers.values():
            if isinstance(candidate, dict):
                table = candidate
                break
    if not isinstance(table, dict):
        return {}
    raw_headers = table.get("http_headers")
    if not isinstance(raw_headers, dict):
        return {}
    return {
        str(k): str(v)
        for k, v in raw_headers.items()
        if isinstance(k, str) and isinstance(v, (str, int, float, bool)) and str(v)
    }


def remove_top_level_keys(path: Union[str, Path], keys: Tuple[str, ...]) -> List[str]:
    """Remove specified top-level keys while preserving comments and sections.

    Returns the list of key names that were removed.
    """
    target = Path(path)
    if not target.is_file():
        return []
    key_set = set(keys)
    text = target.read_text(encoding="utf-8")
    removed: List[str] = []
    out: List[str] = []
    in_section = False
    for line in text.splitlines(keepends=True):
        if not in_section and _SECTION_RE.match(line):
            in_section = True
        if not in_section:
            mkv = _KEY_VAL_RE.match(line)
            if mkv:
                k = _unquote_key(mkv.group(1))
                if k in key_set:
                    removed.append(k)
                    continue
        out.append(line)
    if removed:
        write_text_atomic(target, "".join(out), mode=0o600)
    return removed
