"""Private temporary paths and atomic writes for search-demand exports."""
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path


_NAMES = {
    'yandex': ('YANDEX_QUERIES_FILE', 'яндекс-запросы.csv'),
    'google': ('GOOGLE_QUERIES_FILE', 'google-запросы.csv'),
}


def query_path(source):
    key, name = _NAMES[source]
    explicit = os.environ.get(key)
    if explicit:
        return Path(explicit)
    runner_temp = os.environ.get('RUNNER_TEMP')
    if runner_temp:
        return Path(runner_temp) / name
    # Existing local exports are ignored by Git; Actions use RUNNER_TEMP.
    return Path('audit') / 'продвижение' / name


def data_path(csv_path):
    """The private JSON companion retains periods and the exact returned rows."""
    return Path(str(csv_path) + '.json')


def report_path():
    explicit = os.environ.get('DEMAND_REPORT_FILE')
    if explicit:
        return Path(explicit)
    return Path(os.environ.get('RUNNER_TEMP') or tempfile.gettempdir()) / 'demand-report.txt'


def _check_destination(target):
    try:
        mode = target.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise OSError('output is not a regular file')


@contextmanager
def open_private(path, *, newline=None):
    """Atomically replace a regular file with a mode-0600 private file.

    A failed write leaves the previous output intact. Destination symlinks and
    special files are refused; a temporary file is created in the same folder,
    so replacement does not follow a raced-in symlink or truncate a hard link.
    """
    target = Path(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_destination(target)
    fd, temporary = tempfile.mkstemp(prefix='.demand-', dir=str(target.parent))
    try:
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8', newline=newline) as handle:
            fd = -1
            yield handle
        _check_destination(target)
        os.replace(temporary, target)
    finally:
        if fd != -1:
            os.close(fd)
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
