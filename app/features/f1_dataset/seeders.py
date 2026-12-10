import os
import shutil
from datetime import datetime, timezone

from dotenv import load_dotenv
from splent_framework.seeders.BaseSeeder import BaseSeeder

from app.features.auth.models import User
from app.features.dataset.models import Author, DSMetaData, PublicationType
from app.features.dataset.services import calculate_checksum_and_size
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.validators import validate_dataset_files
from app.features.hubfile.models import Hubfile

# Real results of the 2024 season; see f1_examples/README.md.
F1_DATASETS = [
    {
        "title": "Europa 2024",
        "description": "Resultados de los Grandes Premios de Mónaco e Italia (Monza) de 2024, en un único archivo.",
        "tags": "f1, 2024, europa",
        "files": ["europa_2024.csv"],
    },
    {
        "title": "Carreras nocturnas 2024",
        "description": "Resultados de los Grandes Premios nocturnos de Singapur y Las Vegas de 2024.",
        "tags": "f1, 2024, nocturna",
        "files": ["gp_singapur_2024.csv", "gp_las_vegas_2024.csv"],
    },
    {
        "title": "Carreras con lluvia 2024",
        "description": "Resultados de los Grandes Premios de Canadá y São Paulo de 2024, disputados con lluvia.",
        "tags": "f1, 2024, lluvia",
        "files": ["gp_canada_2024.csv", "gp_sao_paulo_2024.csv"],
    },
]
FIRST_DEPOSITION_ID = 5  # After the four UVL sample datasets.


class F1DatasetSeeder(BaseSeeder):

    priority = 3  # After the users and the UVL datasets

    def run(self):
        user1 = User.query.filter_by(email="user1@example.com").first()
        user2 = User.query.filter_by(email="user2@example.com").first()

        if not user1 or not user2:
            raise Exception("Users not found. Please seed users first.")

        load_dotenv()
        working_dir = os.getenv("WORKING_DIR", "")
        src_folder = os.path.join(working_dir, "app", "features", "f1_dataset", "f1_examples")

        for i, data in enumerate(F1_DATASETS):
            files = [(name, os.path.join(src_folder, name)) for name in data["files"]]
            metrics, errors = validate_dataset_files(files)
            if errors:
                raise Exception(f"Invalid F1 example files: {' '.join(errors)}")

            deposition_id = FIRST_DEPOSITION_ID + i
            ds_meta_data = self.seed(
                [
                    DSMetaData(
                        deposition_id=deposition_id,
                        title=data["title"],
                        description=data["description"],
                        publication_type=PublicationType.DATA_MANAGEMENT_PLAN,
                        publication_doi=f"10.1234/dataset{deposition_id}",
                        dataset_doi=f"10.1234/dataset{deposition_id}",
                        tags=data["tags"],
                    )
                ]
            )[0]
            self.seed(
                [
                    Author(
                        name=f"F1 Author {i+1}",
                        affiliation=f"F1 Affiliation {i+1}",
                        orcid=f"0000-0000-0001-000{i}",
                        ds_meta_data_id=ds_meta_data.id,
                    )
                ]
            )

            user = user1 if i % 2 == 0 else user2
            dataset = self.seed(
                [
                    F1Dataset(
                        user_id=user.id,
                        ds_meta_data_id=ds_meta_data.id,
                        created_at=datetime.now(timezone.utc),
                        **metrics,
                    )
                ]
            )[0]

            dest_folder = os.path.join(working_dir, "uploads", f"user_{user.id}", f"dataset_{dataset.id}")
            os.makedirs(dest_folder, exist_ok=True)
            hubfiles = []
            for name, path in files:
                shutil.copy(path, dest_folder)
                checksum, size = calculate_checksum_and_size(os.path.join(dest_folder, name))
                hubfiles.append(Hubfile(name=name, checksum=checksum, size=size, data_set_id=dataset.id))
            self.seed(hubfiles)
