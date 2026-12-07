"""HTTP integration tests for the f1_dataset feature.

Drive the application through the Flask test client. The ``test_client``
fixture from splent_framework rebuilds a clean DB per test for full isolation.
"""
import pytest

pytestmark = pytest.mark.integration


def test_f1_dataset_index_responds(test_client):
    response = test_client.get("/f1_dataset")
    assert response.status_code == 200, "/f1_dataset did not return 200"
