from flask import Flask
from splent_framework.assets.asset_registry import register_asset
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.dataset.registry import DatasetType, register_dataset_type

f1_dataset_bp = BaseBlueprint("f1_dataset", __name__, template_folder="templates")


def get_f1_explore_options() -> dict:
    from app.features.f1_dataset.services import F1DatasetService

    return F1DatasetService().explore_filter_options()


def init_feature(app: Flask) -> None:
    """Declare this feature's javascript and the F1 dataset type."""
    register_asset("js", "f1_dataset.assets", subfolder="js", filename="scripts.js")
    register_dataset_type(
        DatasetType(
            identity="f1",
            label="F1",
            upload_endpoint="f1_dataset.create_dataset",
            order=20,
            view_template="f1_dataset/_view_dataset.html",
            explore_filters_template="f1_dataset/_explore_filters.html",
        )
    )
    app.add_template_global(get_f1_explore_options, "get_f1_explore_options")
