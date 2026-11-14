"""Query files (R6, R11, KTD17): the dashboard's metric SQL read defensively and analysed like a model.

The directory is walked in sorted order without following symlinks. Only `.sql` regular files are read, at most
1,000 of them and 1 MiB each, as strict UTF-8; each becomes a node `query:<relative path>`. A file that cannot be read
is an unresolved node with a code and no content. Everything else is counted, so the report can say how many files
were ignored.
"""

import hashlib
import os
import stat

from contract_impact import lineage
from contract_impact.errors import AnalysisError

ROLE = "queries"
MAX_FILES = 1000
MAX_BYTES = 1024 * 1024
SUFFIX = ".sql"


def unreadable(code):
    return lineage.NodeLineage(None, {}, set(), None, code)


def read_file(path):
    """The file's text, or the code of an unresolved node: never the content."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None, "symlink" if os.path.islink(path) else "unreadable"
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None, "unreadable"
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError:
        return None, "unreadable"
    finally:
        os.close(descriptor)
    if len(data) > MAX_BYTES:
        return None, "too_large"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "not_utf8"


def walk(directory):
    """(sorted list of (relative path, absolute path) of .sql entries, number of other entries ignored). An unreadable
    directory is an input error, and the walk stops as soon as there are more than MAX_FILES files."""
    found, ignored = [], 0
    pending = [("", directory)]
    while pending:
        prefix, current = pending.pop()
        try:
            with os.scandir(current) as entries:
                listing = sorted(entries, key=lambda e: e.name)
        except OSError:
            raise AnalysisError(ROLE, "unreadable") from None
        for entry in listing:
            relative = f"{prefix}{entry.name}"
            if entry.is_symlink():
                if entry.name.endswith(SUFFIX):
                    found.append((relative, entry.path))
                else:
                    ignored += 1
            elif entry.is_dir(follow_symlinks=False):
                pending.append((f"{relative}/", entry.path))
            elif entry.is_file(follow_symlinks=False) and entry.name.endswith(SUFFIX):
                found.append((relative, entry.path))
            else:
                ignored += 1
            if len(found) > MAX_FILES:
                raise AnalysisError(ROLE, "too_many_files")
    return sorted(found), ignored


def load_queries(directory, manifest, names_by_relation, hashes=None):
    """({key: NodeLineage}, number of ignored files) for every query file under `directory`. When `hashes` is a dict it
    receives, per node key, the SHA-256 of the file's bytes or the code of why it could not be read."""
    if not os.path.isdir(directory) or os.path.islink(directory):
        raise AnalysisError(ROLE, "not_a_directory")
    files, ignored = walk(directory)
    resolve_leaf = lineage.make_resolver(manifest)
    found = {}
    for relative, path in files:
        text, code = read_file(path)
        key = f"query:{relative}"
        if hashes is not None:
            hashes[key] = code or "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        found[key] = unreadable(code) if code else lineage.analyze_sql(text, resolve_leaf, names_by_relation)
    return found, ignored
