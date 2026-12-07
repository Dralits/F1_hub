from flask import Flask
from splent_framework.assets.asset_registry import register_asset
from splent_framework.blueprints.base_blueprint import BaseBlueprint

from app.features.dataset.registry import DatasetType, register_dataset_type

f1_dataset_bp = BaseBlueprint("f1_dataset", __name__, template_folder="templates")


def init_feature(app: Flask) -> None:
    """Declare this feature's javascript and the F1 dataset type.

    The script is served on every page, so its DOM wiring is guarded by a
    check for the F1 upload form. Registering the type adds "Upload F1
    dataset" to the sidebar.
    """
    register_asset("js", "f1_dataset.assets", subfolder="js", filename="scripts.js")
    register_dataset_type(
        DatasetType(identity="f1", label="F1", upload_endpoint="f1_dataset.create_dataset", order=20)
    )
