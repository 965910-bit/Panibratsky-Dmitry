"""Bounded, validated private search-query exports shared by reports and delivery."""
import json
import os
import stat
from datetime import date
from pathlib import Path

from demand_paths import data_path, open_private

MAX_EXPORT_BYTES = 2 * 1024 * 1024
MAX_ROWS = {'yandex': 500, 'google': 1000}


class ExportError(Exception):
    pass


def _period(value):
    if not isinstance(value, dict) or set(value) != {'from', 'to'}:
        raise ExportError('invalid period')
    try:
        first, last = (date.fromisoformat(value[key]) for key in ('from', 'to'))
    except (TypeError, ValueError):
        raise ExportError('invalid period') from None
    if first.isoformat() != value['from'] or last.isoformat() != value['to'] or first > last:
        raise ExportError('invalid period')
    return first, last


def validate(payload, *, expected_source=None):
    if (not isinstance(payload, dict) or set(payload) !=
            {'version', 'source', 'requested', 'actual', 'row_limit_reached', 'rows'}
            or type(payload.get('version')) is not int or payload['version'] != 1):
        raise ExportError('invalid export')
    source = payload.get('source')
    if not isinstance(source, str) or source not in MAX_ROWS or (expected_source is not None and source != expected_source):
        raise ExportError('invalid source')
    requested = _period(payload.get('requested'))
    actual = payload.get('actual')
    if actual is not None:
        returned = _period(actual)
        if returned[0] < requested[0] or returned[1] > requested[1]:
            raise ExportError('returned period outside request')
    if type(payload.get('row_limit_reached')) is not bool:
        raise ExportError('invalid limit flag')
    rows = payload.get('rows')
    if not isinstance(rows, list) or len(rows) > MAX_ROWS[source]:
        raise ExportError('invalid rows')
    for row in rows:
        if (not isinstance(row, list) or len(row) != 2 or not isinstance(row[0], str)
                or not row[0].strip() or len(row[0]) > 20000
                or type(row[1]) is not int or not 1 <= row[1] <= 10**15):
            raise ExportError('invalid row')
    return payload


def write(csv_path, source, rows, metadata):
    """Write a JSON companion; the caller writes its legacy CSV separately."""
    payload = {'version': 1, 'source': source, **metadata,
               'rows': [[phrase, count] for phrase, count in rows]}
    validate(payload, expected_source=source)
    serialized = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    if len(serialized.encode('utf-8')) > MAX_EXPORT_BYTES:
        raise ExportError('export too large')
    target = data_path(csv_path)
    with open_private(target) as handle:
        handle.write(serialized)
    return target


def read(path, *, expected_source=None):
    """Read a bounded regular file without following a final symlink."""
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(Path(path), flags)
        try:
            with os.fdopen(fd, 'rb') as handle:
                fd = -1
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_EXPORT_BYTES:
                    raise ExportError('invalid export file')
                raw = handle.read(MAX_EXPORT_BYTES + 1)
        finally:
            if fd != -1:
                os.close(fd)
        if len(raw) > MAX_EXPORT_BYTES:
            raise ExportError('export too large')
        payload = json.loads(raw.decode('utf-8'))
    except (OSError, TypeError, UnicodeError, ValueError):
        raise ExportError('invalid export file') from None
    return validate(payload, expected_source=expected_source)
