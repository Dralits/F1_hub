"""Keeps the search index in step with the database, and rebuilds it.

After each flush the session notes the datasets its changes touch. Once the
transaction commits they are indexed again, or removed from the index when they
are gone or not published. Inside a request this waits until the view returns,
because an edit moves the new files into the dataset folder after committing,
and the contents of the files are indexed too.
"""

import logging
from itertools import chain

import click
from flask import after_this_request, current_app, has_app_context, has_request_context, request
from flask.cli import with_appcontext
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app import db
from app.features.dataset.models import BaseDataset, DSMetaData
from app.features.explore.search import SearchEngine, SearchUnavailable, build_document
from app.features.featuremodel.models import FeatureModel
from app.features.hubfile.models import Hubfile

logger = logging.getLogger(__name__)

PENDING = "explore_search_pending"  # In session.info, then in the environ of the request.


def register_index_hooks() -> None:
    if not event.contains(Session, "after_flush", _note_changes):
        event.listen(Session, "after_flush", _note_changes)
        event.listen(Session, "after_commit", _apply_changes)


def _note_changes(session, flush_context) -> None:
    if not has_app_context() or not current_app.config.get("ELASTICSEARCH_URL"):
        return
    # ("dataset", id), or ("metadata", id) of the DSMetaData of a dataset.
    pending = session.info.setdefault(PENDING, set())
    for obj in chain(session.new, session.dirty, session.deleted):
        if isinstance(obj, BaseDataset):
            pending.add(("dataset", obj.id))
        elif isinstance(obj, (Hubfile, FeatureModel)):
            pending.add(("dataset", obj.data_set_id))
        elif isinstance(obj, DSMetaData):
            pending.add(("metadata", obj.id))


def _apply_changes(session) -> None:
    changes = session.info.pop(PENDING, None)
    if not changes:
        return
    if not has_request_context():
        refresh(changes)
        return
    # Kept on the request, not on g, which the requests of a test may share.
    pending = request.environ.get(PENDING)
    if pending is None:
        pending = request.environ[PENDING] = set()

        @after_this_request
        def refresh_after_the_view(response):
            refresh(pending)
            return response

    pending.update(changes)


def refresh(changes: set) -> None:
    """Index the touched datasets again. A failure is logged: it never breaks the write."""
    try:
        # A session of its own: the one committing cannot run queries from its commit hook.
        with Session(db.engine) as reader:
            ids = {key for kind, key in changes if kind == "dataset"} - {None}
            metadata_ids = {key for kind, key in changes if kind == "metadata"}
            if metadata_ids:
                ids |= set(reader.scalars(select(BaseDataset.id).where(BaseDataset.ds_meta_data_id.in_(metadata_ids))))
            datasets = reader.scalars(select(BaseDataset).where(BaseDataset.id.in_(ids))).all()
            documents = [build_document(dataset) for dataset in datasets if dataset.ds_meta_data.dataset_doi]
        SearchEngine.from_config().write(documents, deleted_ids=ids - {doc["id"] for doc in documents})
    except Exception as exc:
        logger.warning("Search index not updated; `rosemary search:reindex` rebuilds it: %s", exc)


def reindex(wait: float = 0) -> None:
    """Rebuild the index from the published datasets. Shared by the flask and rosemary commands."""
    engine = SearchEngine.from_config()
    if engine is None:
        raise click.ClickException("ELASTICSEARCH_URL is not set.")
    if wait and not engine.wait_until_available(wait):
        raise click.ClickException(f"Elasticsearch at {engine.url} did not answer in {wait} seconds.")
    with Session(db.engine) as reader:
        query = select(BaseDataset).join(BaseDataset.ds_meta_data).where(DSMetaData.dataset_doi.isnot(None))
        documents = [build_document(dataset) for dataset in reader.scalars(query)]
    try:
        count = engine.rebuild(documents)
    except SearchUnavailable as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Indexed {count} datasets.")


@click.command("search-reindex", help="Rebuild the search index of the explorer from the database.")
@click.option("--wait", default=0, help="Seconds to wait for Elasticsearch to start.")
@with_appcontext
def reindex_command(wait):
    reindex(wait)
