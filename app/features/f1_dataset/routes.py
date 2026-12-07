import logging

from flask import jsonify, render_template, request
from flask_login import current_user, login_required

from app.features.dataset.services import DataSetService
from app.features.f1_dataset import f1_dataset_bp
from app.features.f1_dataset.forms import F1DatasetForm
from app.features.f1_dataset.services import F1DatasetService
from app.features.f1_dataset.validators import EVENT_COLUMNS, OPTIONAL_DRIVER_COLUMNS, REQUIRED_DRIVER_COLUMNS

logger = logging.getLogger(__name__)

dataset_service = DataSetService()
f1_dataset_service = F1DatasetService()


@f1_dataset_bp.route("/f1_dataset/upload", methods=["GET"])
@login_required
def create_dataset():
    return render_template(
        "f1_dataset/upload_dataset.html",
        form=F1DatasetForm(),
        event_columns=EVENT_COLUMNS,
        required_driver_columns=REQUIRED_DRIVER_COLUMNS,
        optional_driver_columns=OPTIONAL_DRIVER_COLUMNS,
    )


@f1_dataset_bp.route("/f1_dataset/upload", methods=["POST"])
@login_required
def upload_dataset():
    """Create the F1 dataset and publish it, through the flow shared by every dataset type."""
    form = F1DatasetForm()
    if not form.validate_on_submit():
        return jsonify({"message": form.get_error_message()}), 400

    result = dataset_service.upload_dataset(
        form=form,
        current_user=current_user,
        creator_fn=f1_dataset_service.create_from_form,
    )
    return jsonify({"message": result["message"]}), result["code"]


@f1_dataset_bp.route("/f1_dataset/file/upload", methods=["POST"])
@login_required
def upload_file():
    result = f1_dataset_service.save_temp_csv(request.files.get("file"), current_user)
    payload = {key: value for key, value in result.items() if key != "code"}
    return jsonify(payload), result["code"]


@f1_dataset_bp.route("/f1_dataset/file/delete", methods=["POST"])
@login_required
def delete_file():
    filename = (request.get_json(silent=True) or {}).get("file")
    result = f1_dataset_service.delete_temp_file(filename, current_user)
    return jsonify({"message": result["message"]}), result["code"]
