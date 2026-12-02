import os

from flask import Flask
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService

fakenodo_bp = BaseBlueprint("fakenodo", __name__, template_folder="templates")


def default_storage_path(app: Flask) -> str | None:
    """Where fakenodo keeps its depositions for this app.

    Tests get a fresh in-memory store per app. Anywhere else the depositions go
    to a JSON file under the uploads folder, next to the dataset files they
    describe, so they survive the dev server's auto-reload and are wiped by
    ``rosemary clear:uploads`` together with them.
    """
    if app.config.get("TESTING"):
        return None
    return os.path.join(os.getenv("WORKING_DIR", ""), "uploads", "fakenodo", "depositions.json")


def init_feature(app: Flask) -> None:
    """Give the app its fakenodo service.

    fakenodo has no javascript, so unlike most features it registers no asset.
    """
    app.config.setdefault("FAKENODO_STORAGE_PATH", default_storage_path(app))
    app.extensions["fakenodo"] = FakenodoService(FakenodoRepository(app.config["FAKENODO_STORAGE_PATH"]))
