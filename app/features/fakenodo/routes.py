"""HTTP interface of fakenodo, shaped like the Zenodo deposition API.

The API lives under ``/fakenodo/api/deposit/depositions``, mirroring Zenodo's
``/api/deposit/depositions``, so switching is only a matter of pointing
``ZENODO_API_URL`` at it. Any ``access_token`` is accepted (or none at all).
Records are browsable at ``/fakenodo/records/<id>``, which is where the
dataset page links to when fakenodo is in use.
"""

from flask import abort, current_app, jsonify, render_template, request, url_for

from app.features.fakenodo import fakenodo_bp
from app.features.fakenodo.services import DRAFT, FakenodoError, FakenodoService, build_doi

API = "/fakenodo/api/deposit/depositions"


def _service() -> FakenodoService:
    return current_app.extensions["fakenodo"]


@fakenodo_bp.errorhandler(FakenodoError)
def _handle_fakenodo_error(error: FakenodoError):
    # Zenodo answers errors as {"status": <code>, "message": <text>}.
    return jsonify({"status": error.status, "message": error.message}), error.status


# ── serialisation ───────────────────────────────────────────────────────────


def _serialize_file(deposition_id: int, file: dict) -> dict:
    self_url = url_for("fakenodo.api_delete_file", deposition_id=deposition_id, file_id=file["id"], _external=True)
    return {**file, "links": {"self": self_url}}


def serialize_deposition(deposition: dict, latest_draft: dict | None = None) -> dict:
    """Render a deposition the way the Zenodo API does."""
    deposition_id = deposition["id"]
    metadata = {
        **deposition["metadata"],
        # Zenodo pre-reserves the DOI the deposition will get once published.
        "prereserve_doi": {"doi": build_doi(deposition_id), "recid": deposition_id},
    }
    links = {
        "self": url_for("fakenodo.api_get_deposition", deposition_id=deposition_id, _external=True),
        "html": url_for("fakenodo.record", deposition_id=deposition_id, _external=True),
        "files": url_for("fakenodo.api_list_files", deposition_id=deposition_id, _external=True),
        "publish": url_for("fakenodo.api_publish", deposition_id=deposition_id, _external=True),
        "newversion": url_for("fakenodo.api_new_version", deposition_id=deposition_id, _external=True),
    }
    if deposition["state"] != DRAFT:
        links["record"] = links["html"]
        links["doi"] = f"https://doi.org/{deposition['doi']}"
    if latest_draft is not None:
        links["latest_draft"] = url_for("fakenodo.api_get_deposition", deposition_id=latest_draft["id"], _external=True)

    return {
        "id": deposition_id,
        "record_id": deposition_id,
        "conceptrecid": str(deposition["conceptrecid"]),
        "doi": deposition["doi"] or "",
        "doi_url": f"https://doi.org/{deposition['doi']}" if deposition["doi"] else "",
        "conceptdoi": deposition["conceptdoi"] or "",
        "title": deposition["metadata"].get("title", ""),
        "metadata": metadata,
        "state": deposition["state"],
        "submitted": deposition["submitted"],
        "files": [_serialize_file(deposition_id, f) for f in deposition["files"]],
        "created": deposition["created"],
        "modified": deposition["modified"],
        "links": links,
    }


def _json_body() -> dict:
    """The request's JSON object; an empty body counts as ``{}``."""
    if not request.get_data():
        return {}
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise FakenodoError(400, "The request body must be a JSON object")
    return body


# ── deposition API ──────────────────────────────────────────────────────────


@fakenodo_bp.route(API, methods=["GET"])
def api_list_depositions():
    return jsonify([serialize_deposition(d) for d in _service().list_depositions()]), 200


@fakenodo_bp.route(API, methods=["POST"])
def api_create_deposition():
    deposition = _service().create_deposition(_json_body().get("metadata", {}))
    return jsonify(serialize_deposition(deposition)), 201


@fakenodo_bp.route(f"{API}/<int:deposition_id>", methods=["GET"])
def api_get_deposition(deposition_id):
    return jsonify(serialize_deposition(_service().get_deposition(deposition_id))), 200


@fakenodo_bp.route(f"{API}/<int:deposition_id>", methods=["PUT"])
def api_update_deposition(deposition_id):
    body = _json_body()
    if "metadata" not in body:
        raise FakenodoError(400, "The request body must contain 'metadata'")
    deposition = _service().update_metadata(deposition_id, body["metadata"])
    return jsonify(serialize_deposition(deposition)), 200


@fakenodo_bp.route(f"{API}/<int:deposition_id>", methods=["DELETE"])
def api_delete_deposition(deposition_id):
    _service().delete_deposition(deposition_id)
    return "", 204


# ── files ───────────────────────────────────────────────────────────────────


@fakenodo_bp.route(f"{API}/<int:deposition_id>/files", methods=["GET"])
def api_list_files(deposition_id):
    deposition = _service().get_deposition(deposition_id)
    return jsonify([_serialize_file(deposition_id, f) for f in deposition["files"]]), 200


@fakenodo_bp.route(f"{API}/<int:deposition_id>/files", methods=["POST"])
def api_upload_file(deposition_id):
    upload = request.files.get("file")
    if upload is None:
        raise FakenodoError(400, "Send the file as multipart/form-data in the 'file' field")
    filename = request.form.get("name") or upload.filename
    file = _service().add_file(deposition_id, filename, upload.read())
    return jsonify(_serialize_file(deposition_id, file)), 201


@fakenodo_bp.route(f"{API}/<int:deposition_id>/files/<file_id>", methods=["DELETE"])
def api_delete_file(deposition_id, file_id):
    _service().delete_file(deposition_id, file_id)
    return "", 204


# ── actions ─────────────────────────────────────────────────────────────────


@fakenodo_bp.route(f"{API}/<int:deposition_id>/actions/publish", methods=["POST"])
def api_publish(deposition_id):
    return jsonify(serialize_deposition(_service().publish(deposition_id))), 202


@fakenodo_bp.route(f"{API}/<int:deposition_id>/actions/newversion", methods=["POST"])
def api_new_version(deposition_id):
    # Like Zenodo, the answer is the original deposition; the new draft is at
    # links.latest_draft.
    deposition, draft = _service().new_version(deposition_id)
    return jsonify(serialize_deposition(deposition, latest_draft=draft)), 201


# ── web pages ───────────────────────────────────────────────────────────────


@fakenodo_bp.route("/fakenodo", methods=["GET"])
def index():
    return render_template("fakenodo/index.html", depositions=_service().list_depositions())


@fakenodo_bp.route("/fakenodo/records/<int:deposition_id>", methods=["GET"])
def record(deposition_id):
    service = _service()
    try:
        deposition = service.get_deposition(deposition_id)
    except FakenodoError:
        abort(404)
    versions = service.list_versions(deposition["conceptrecid"])
    return render_template("fakenodo/record.html", deposition=deposition, versions=versions)
