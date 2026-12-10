from flask_restful import abort
from splent_framework.resources.generic_resource import create_resource
from splent_framework.serialisers.serializer import Serializer

from app import db
from app.features.dataset.models import BaseDataset

file_fields = {"file_id": "id", "file_name": "name", "size": "get_formatted_size"}
file_serializer = Serializer(file_fields)

dataset_fields = {
    "dataset_id": "id",
    "dataset_type": "dataset_type",
    "created": "created_at",
    "name": "name",
    "doi": "get_uvlhub_doi",
    "files": "files",
}

dataset_serializer = Serializer(dataset_fields, related_serializers={"files": file_serializer})

_BaseDataSetResource = create_resource(BaseDataset, dataset_serializer)


class DataSetResource(_BaseDataSetResource):
    def get(self, id=None):
        if id is not None:
            if db.session.get(BaseDataset, id) is None:
                abort(404, message="DataSet not found")
            return super().get(id=id)
        return super().get()


def init_blueprint_api(api):
    """Function to register resources with the provided Flask-RESTful Api instance."""
    api.add_resource(DataSetResource, "/api/v1/datasets/", endpoint="datasets")
    api.add_resource(DataSetResource, "/api/v1/datasets/<int:id>", endpoint="dataset")
