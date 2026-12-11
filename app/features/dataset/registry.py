"""Registry of the dataset types, each declared from its feature's ``init_feature()``.

Shared code, such as the sidebar, the explorer and the dataset page, asks the
registry for what each type adds instead of naming the types.
"""

from dataclasses import dataclass
from typing import Optional

DEFAULT_VIEW_TEMPLATE = "dataset/_dataset_files.html"


@dataclass(frozen=True)
class DatasetType:
    identity: str  # value of BaseDataset.dataset_type
    label: str
    upload_endpoint: str
    order: int = 100
    # Part of the dataset page with what is specific to the type (files, metrics...).
    view_template: str = DEFAULT_VIEW_TEMPLATE
    # Extra filters of the explorer, shown when the type is selected.
    explore_filters_template: Optional[str] = None


_dataset_types: dict[str, DatasetType] = {}


def register_dataset_type(dataset_type: DatasetType) -> None:
    _dataset_types[dataset_type.identity] = dataset_type


def get_dataset_types() -> list[DatasetType]:
    return sorted(_dataset_types.values(), key=lambda t: (t.order, t.label))


def get_view_template(identity: str) -> str:
    dataset_type = _dataset_types.get(identity)
    return dataset_type.view_template if dataset_type else DEFAULT_VIEW_TEMPLATE
