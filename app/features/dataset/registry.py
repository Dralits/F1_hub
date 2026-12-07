"""Registry of the dataset types, each declared from its feature's ``init_feature()``.

Shared code, such as the sidebar, lists the types from here instead of naming them.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetType:
    identity: str  # value of BaseDataset.dataset_type
    label: str
    upload_endpoint: str
    order: int = 100


_dataset_types: dict[str, DatasetType] = {}


def register_dataset_type(dataset_type: DatasetType) -> None:
    _dataset_types[dataset_type.identity] = dataset_type


def get_dataset_types() -> list[DatasetType]:
    return sorted(_dataset_types.values(), key=lambda t: (t.order, t.label))
