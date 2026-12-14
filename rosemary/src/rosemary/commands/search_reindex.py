import click
from flask.cli import with_appcontext


@click.command("search:reindex", help="Rebuilds the search index of the explorer from the database.")
@click.option("--wait", default=0, help="Seconds to wait for Elasticsearch to start.")
@with_appcontext
def search_reindex(wait):
    from app.features.explore.indexing import reindex

    reindex(wait)
