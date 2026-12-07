"""End-to-end browser tests for the f1_dataset feature.

Driven by the selenium grid started by::

    docker compose -f docker/docker-compose.dev.yml up

Run with::

    rosemary test f1_dataset --e2e

The driver comes from ``tests/selenium_support``, not from
``splent_framework.selenium.common``. The framework helper builds a local
Chrome through webdriver_manager, and there is no browser inside
web_app_container, so it cannot reach the grid. See that module's docstring.

These tests run against the live application and the seeded development
database, not the test database. There is no fixture and no reset between
tests, so keep them read-only or clean up after yourself.
"""

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from tests.selenium_support import close_driver, get_host_for_selenium_testing, initialize_driver

pytestmark = pytest.mark.e2e


def test_f1_upload_page_asks_anonymous_visitors_to_log_in():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/f1_dataset/upload")
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.TAG_NAME, "body")))

        # The feature has to be declared in [tool.splent] in the root
        # pyproject.toml to be loaded; otherwise this route is the 404 page.
        assert "Page not found" not in driver.title, (
            "/f1_dataset/upload rendered the 404 page. Add 'f1_dataset' to [tool.splent] "
            "in the root pyproject.toml and restart the app."
        )
        assert "/login" in driver.current_url
    finally:
        close_driver(driver)
