import logging

from flask import render_template

from app.features.dataset.services import DataSetService
from app.features.hubfile.services import HubfileService
from app.features.public import public_bp

logger = logging.getLogger(__name__)

dataset_service = DataSetService()
hubfile_service = HubfileService()


@public_bp.route("/")
def index():
    logger.info("Access index")
    return render_template(
        "public/index.html",
        datasets=dataset_service.latest_synchronized(),
        datasets_counter=dataset_service.count_synchronized_datasets(),
        files_counter=hubfile_service.count(),
        total_dataset_downloads=dataset_service.total_dataset_downloads(),
        total_file_downloads=hubfile_service.total_hubfile_downloads(),
        total_dataset_views=dataset_service.total_dataset_views(),
        total_file_views=hubfile_service.total_hubfile_views(),
    )
