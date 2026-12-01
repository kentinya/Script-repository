"""Decode flat, time-ordered signal packets from Excel cell strings."""
import ast
import csv
import io
import json
import re
import unicodedata

_MISSING = {'', 'null', 'none', 'nan', 'nat', 'n/a', '<na>', 'na'}
_STATES = {'on', 'off', 'true', 'false', 'enabled', 'disabled', 'auto',
           'manual', 'invalid', 'error', 'unknown', 'fault', 'unavailable'}
_GROUPED = re.compile(r'[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?')
_NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')


def _normalize(s):
    return s.strip().lstrip('\ufeff').translate(str.maketrans('［］，；−', '[],;-')).strip()


def _unwrap_sequence(values, depth, expected):
    # Some exporters put the entire packet in a single quoted list member.
    if len(values) == 1 and depth < 5:
        item = values[0]
        if isinstance(item, (list, tuple)):
            return _unwrap_sequence(list(item), depth + 1, expected)
        if isinstance(item, str):
            nested = decode_sequence(item, expected, depth + 1)
            if nested is not None:
                return nested
    return list(values)


def _split(body):
    # CSV-aware parsing preserves empty slots and quotes around individual values.
    if ',' in body:
        body = body.replace('\r', ' ').replace('\n', ' ')
    elif ';' in body:
        body = body.replace(';', ',').replace('\r', ' ').replace('\n', ' ')
    elif '\n' in body or '\r' in body:
        body = re.sub(r'\r\n|\r|\n', ',', body.strip())
    try:
        return next(csv.reader(io.StringIO(body), skipinitialspace=True))
    except (csv.Error, StopIteration):
        return body.split(',')


def decode_sequence(text, expected=10, depth=0):
    """Return a packet's elements, or None if the cell is a scalar.

    Accept explicit arrays and bare comma/semicolon/newline-separated packets.
    Exactly `expected` elements count as a packet, including arbitrary textual
    states and empty positions. Shorter/longer bare packets are accepted if all
    tokens are numeric, missing, or known states. Preserve ordinary text and
    ambiguous grouped numbers such as 1,234.5 as scalar values.
    """
    if not isinstance(text, str) or depth > 5:
        return None
    s = _normalize(text)
    if not s:
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        inner = None
        for parser in (json.loads, ast.literal_eval):
            try:
                value = parser(s)
                if isinstance(value, str):
                    inner = value
                    break
            except (ValueError, SyntaxError, TypeError):
                pass
        if inner is None and s[0] not in s[1:-1]:
            inner = s[1:-1]
        if inner is not None:
            result = decode_sequence(inner, expected, depth + 1)
            if result is not None:
                return result
    if s.startswith('[') and s.endswith(']'):
        if not s[1:-1].strip():
            return []
        for parser in (json.loads, ast.literal_eval):
            try:
                values = parser(s)
                if isinstance(values, (list, tuple)):
                    return _unwrap_sequence(values, depth, expected)
            except (ValueError, SyntaxError, TypeError):
                pass
        return _unwrap_sequence(_split(s[1:-1]), depth, expected)
    if not any(sep in s for sep in (',', ';', '\n', '\r')):
        return None
    values = _split(s)
    if len(values) < 2:
        return _unwrap_sequence(values, depth, expected) if len(values) == 1 and values[0] != s else None
    if len(values) == expected:
        return values
    normalized = unicodedata.normalize('NFKC', s)
    if _GROUPED.fullmatch(normalized):
        return None
    tokens = [unicodedata.normalize('NFKC', v.strip()).strip("\"'").strip() for v in values]
    if all(_NUMBER.fullmatch(v) or v.casefold() in _MISSING | _STATES for v in tokens):
        return values
    return None
