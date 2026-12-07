from flask import Flask
from flask_restful import Api
from splent_framework.assets.asset_registry import register_asset
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.dataset.api import init_blueprint_api
from app.features.dataset.registry import DatasetType, get_dataset_types, register_dataset_type

dataset_bp = BaseBlueprint("dataset", __name__, template_folder="templates")


api = Api(dataset_bp)
init_blueprint_api(api)


def init_feature(app: Flask) -> None:
    """Declare this feature's javascript, its UVL dataset type and the registry's template global."""
    register_asset("js", "dataset.assets", subfolder="js", filename="scripts.js")
    register_dataset_type(DatasetType(identity="uvl", label="UVL", upload_endpoint="dataset.create_dataset", order=10))
    # The sidebar in base_template.html lists an upload entry per dataset type.
    app.add_template_global(get_dataset_types, "get_dataset_types")
