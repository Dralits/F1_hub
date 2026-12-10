from flask import Flask
from flask_restful import Api
from splent_framework.assets.asset_registry import register_asset
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.dataset.api import init_blueprint_api
from app.features.dataset.registry import DatasetType, get_dataset_types, get_view_template, register_dataset_type

dataset_bp = BaseBlueprint("dataset", __name__, template_folder="templates")


api = Api(dataset_bp)
init_blueprint_api(api)


def init_feature(app: Flask) -> None:
    """Declare this feature's javascript and the UVL dataset type, and expose the types to the templates."""
    register_asset("js", "dataset.assets", subfolder="js", filename="scripts.js")
    register_dataset_type(
        DatasetType(
            identity="uvl",
            label="UVL",
            upload_endpoint="dataset.create_dataset",
            order=10,
            view_template="dataset/_uvl_models.html",
        )
    )
    app.add_template_global(get_dataset_types, "get_dataset_types")
    app.add_template_global(get_view_template, "get_view_template")
