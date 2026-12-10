import logging
import uuid

from flask import (
    abort,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from app.features.dataset import dataset_bp
from app.features.dataset.forms import DataSetBuildForm, DataSetEditForm, DataSetForm
from app.features.dataset.services import (
    CartService,
    DataSetService,
    DOIMappingService,
    DSDownloadRecordService,
    DSMetaDataService,
    DSViewRecordService,
    UVLDatasetService,
)
from app.features.hubfile.services import HubfileDownloadRecordService

logger = logging.getLogger(__name__)


dataset_service = DataSetService()
uvl_dataset_service = UVLDatasetService()
dsmetadata_service = DSMetaDataService()
doi_mapping_service = DOIMappingService()
ds_view_record_service = DSViewRecordService()
cart_service = CartService()
hubfile_download_record_service = HubfileDownloadRecordService()


@dataset_bp.route("/dataset/upload", methods=["GET"])
@login_required
def create_dataset():
    return render_template("dataset/upload_dataset.html", form=DataSetForm())


@dataset_bp.route("/dataset/upload", methods=["POST"])
@login_required
def upload_dataset():
    form = DataSetForm()
    if not form.validate_on_submit():
        return jsonify({"message": form.errors}), 400

    result = dataset_service.upload_dataset(
        form=form,
        current_user=current_user,
        creator_fn=uvl_dataset_service.create_from_form,
    )
    return jsonify({"message": result["message"]}), result["code"]


@dataset_bp.route("/dataset/<int:dataset_id>/edit", methods=["GET", "POST"])
@login_required
def edit_dataset(dataset_id):
    dataset = dataset_service.get_or_404(dataset_id)
    if dataset.user_id != current_user.id:
        abort(403)
    if not dataset_service.is_published(dataset):
        abort(404)

    form = DataSetEditForm.for_dataset(dataset)
    error, status = None, 200
    if request.method == "POST":
        if form.validate_on_submit():
            result = dataset_service.edit_dataset(
                dataset,
                metadata=form.get_dsmetadata(),
                new_files=form.get_new_files(),
                remove_file_ids=form.remove_files.data or [],
            )
            if result["status"] == "ok":
                flash(result["message"], "success")
                return redirect(url_for("dataset.subdomain_index", doi=result["doi"]))
            error, status = result["message"], result["code"]
        else:
            status = 400

    return render_template("dataset/edit_dataset.html", form=form, dataset=dataset, error=error), status


@dataset_bp.route("/dataset/cart", methods=["GET"])
def cart():
    """The files in the cart: to download together or, logged in, to build a dataset from."""
    return render_template("dataset/cart.html", form=DataSetBuildForm(), files=cart_service.get_files(current_user))


@dataset_bp.route("/dataset/cart", methods=["POST"])
@login_required
def build_dataset_from_cart():
    files = cart_service.get_files(current_user)
    form = DataSetBuildForm()
    if not form.validate_on_submit():
        return render_template("dataset/cart.html", form=form, files=files), 400

    result = dataset_service.build_from_files(form, current_user, files)
    if result["status"] == "error":
        return render_template("dataset/cart.html", form=form, files=files, error=result["message"]), result["code"]

    cart_service.clear(current_user)
    doi = result["dataset"].ds_meta_data.dataset_doi
    if result["status"] == "ok" and doi:
        flash("Your dataset has been created and published.", "success")
        return redirect(url_for("dataset.subdomain_index", doi=doi))
    flash("Your dataset has been created, but it could not be published on Zenodo.", "warning")
    return redirect(url_for("dataset.list_dataset"))


@dataset_bp.route("/dataset/cart/add", methods=["POST"])
def add_to_cart():
    """Add files, or every file of a dataset. A JSON request (from explore) gets the result as JSON."""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        dataset = dataset_service.get_by_id(data.get("dataset_id")) if isinstance(data.get("dataset_id"), int) else None
        if dataset is None:
            return jsonify({"message": "Choose a dataset that exists.", "count": cart_service.count(current_user)}), 400
        result = cart_service.add_dataset(current_user, dataset)
        return jsonify({"message": result["message"], "count": result["count"]}), result["code"]

    result = cart_service.add(current_user, request.form.getlist("file_ids", type=int))
    flash(result["message"], "success" if result["status"] == "ok" else "danger")
    # Back to the dataset page the files were picked on; only a path of this site.
    back = request.form.get("next", "")
    if not back.startswith("/") or back.startswith("//"):
        back = url_for("dataset.cart")
    return redirect(back)


@dataset_bp.route("/dataset/cart/remove/<int:file_id>", methods=["POST"])
def remove_from_cart(file_id):
    cart_service.remove(current_user, file_id)
    return redirect(url_for("dataset.cart"))


@dataset_bp.route("/dataset/cart/clear", methods=["POST"])
def clear_cart():
    cart_service.clear(current_user)
    return redirect(url_for("dataset.cart"))


@dataset_bp.route("/dataset/cart/download", methods=["GET"])
def download_cart():
    """One ZIP with the files of the cart, a folder per source dataset. Each file's download is recorded."""
    files = cart_service.get_files(current_user)
    if not files:
        flash("Your cart is empty.", "warning")
        return redirect(url_for("dataset.cart"))

    tmp_dir, zip_name = cart_service.build_archive(files)
    cookie = request.cookies.get("file_download_cookie") or str(uuid.uuid4())
    resp = make_response(send_from_directory(tmp_dir, zip_name, as_attachment=True, mimetype="application/zip"))
    for file in files:
        hubfile_download_record_service.record_download(current_user, file.id, cookie)
    resp.set_cookie("file_download_cookie", cookie, max_age=60 * 60 * 24 * 365 * 2)
    return resp


@dataset_bp.route("/dataset/list", methods=["GET", "POST"])
@login_required
def list_dataset():
    return render_template(
        "dataset/list_datasets.html",
        datasets=dataset_service.get_synchronized(current_user.id),
        local_datasets=dataset_service.get_unsynchronized(current_user.id),
    )


@dataset_bp.route("/dataset/file/upload", methods=["POST"])
@login_required
def upload():
    result = uvl_dataset_service.save_temp_uvl(request.files.get("file"), current_user)
    payload = {"message": result["message"]}
    if "filename" in result:
        payload["filename"] = result["filename"]
    return jsonify(payload), result["code"]


@dataset_bp.route("/dataset/file/delete", methods=["POST"])
@login_required
def delete():
    filename = (request.get_json() or {}).get("file")
    result = uvl_dataset_service.delete_temp_file(filename, current_user)
    payload = {k: result[k] for k in ("message", "error") if k in result}
    return jsonify(payload), result["code"]


@dataset_bp.route("/dataset/download/<int:dataset_id>", methods=["GET"])
def download_dataset(dataset_id):
    dataset = dataset_service.get_or_404(dataset_id)
    tmp_dir, zip_name = dataset_service.build_download_archive(dataset)

    cookie = request.cookies.get("download_cookie") or str(uuid.uuid4())
    resp = make_response(send_from_directory(tmp_dir, zip_name, as_attachment=True, mimetype="application/zip"))
    if not request.cookies.get("download_cookie"):
        resp.set_cookie("download_cookie", cookie, max_age=60 * 60 * 24 * 365 * 2)

    DSDownloadRecordService().record_download(current_user, dataset_id, cookie)
    return resp


@dataset_bp.route("/doi/<path:doi>/", methods=["GET"])
def subdomain_index(doi):
    new_doi = doi_mapping_service.get_new_doi(doi)
    if new_doi:
        return redirect(url_for("dataset.subdomain_index", doi=new_doi), code=302)

    ds_meta_data = dsmetadata_service.filter_by_doi(doi)

    if not ds_meta_data:
        abort(404)

    dataset = ds_meta_data.data_set

    user_cookie = ds_view_record_service.create_cookie(dataset=dataset)
    resp = make_response(render_template("dataset/view_dataset.html", dataset=dataset))
    resp.set_cookie("view_cookie", user_cookie, max_age=60 * 60 * 24 * 365 * 2)

    return resp


@dataset_bp.route("/dataset/unsynchronized/<int:dataset_id>/", methods=["GET"])
@login_required
def get_unsynchronized_dataset(dataset_id):
    dataset = dataset_service.get_unsynchronized_dataset(current_user.id, dataset_id)

    if not dataset:
        abort(404)

    return render_template("dataset/view_dataset.html", dataset=dataset)
