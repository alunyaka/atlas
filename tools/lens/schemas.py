"""Collect static SQL, API contracts and source-level technology evidence."""
from pathlib import PurePosixPath

from .schema_contracts import api_file, contracts
from .schema_python import python_queries
from .schema_sources import LANG, source_files
from .schema_sql import Database


def accepts(path):
    file = PurePosixPath(path)
    return file.suffix.lower() in {".sql", ".proto", *LANG} or api_file(file)


def collect(files, graph):
    db = Database(graph)
    db.migrations(files)
    python_queries(files, db)
    db.resolve()
    source_files(files, graph)
    contracts(files, graph)
