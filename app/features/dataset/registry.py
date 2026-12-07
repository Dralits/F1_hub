"""Registry of the dataset types the hub supports.

Each type of dataset (UVL, F1, ...) lives in its own feature and declares
itself here from its ``init_feature()``. Code shared by every type asks the
registry instead of naming the types, so adding or removing a type only
touches its own feature and ``[tool.splent]``. For now the sidebar lists an
upload entry per registered type.

Registration is idempotent by identity: ``create_app()`` runs once per test
session and again on reload, and must not duplicate entries.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class DatasetType:
    # Polymorphic identity: the value of BaseDataset.dataset_type.
    identity: str
    # Short human name, such as "UVL" or "F1".
    label: str
    # Flask endpoint of the type's upload page.
    upload_endpoint: str
    # Lower sorts first wherever the types are listed.
    order: int = 100


_dataset_types: dict[str, DatasetType] = {}


def register_dataset_type(dataset_type: DatasetType) -> None:
    _dataset_types[dataset_type.identity] = dataset_type


def get_dataset_types() -> list[DatasetType]:
    """Every registered type, sorted by (order, label)."""
    return sorted(_dataset_types.values(), key=lambda t: (t.order, t.label))


def get_dataset_type(identity: str) -> Optional[DatasetType]:
    return _dataset_types.get(identity)
