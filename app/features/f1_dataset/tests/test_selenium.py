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
from selenium.webdriver.support.ui import Select, WebDriverWait

from tests.selenium_support import close_driver, get_host_for_selenium_testing, initialize_driver

pytestmark = pytest.mark.e2e

# Seeded development data: the F1 datasets of F1DatasetSeeder.
SEEDED_F1_TITLES = {"Europa 2024", "Carreras nocturnas 2024", "Carreras con lluvia 2024"}
EUROPE_DOI = "10.1234/dataset5"
RAIN_TITLE = "Carreras con lluvia 2024"


def log_in(driver, host):
    driver.get(f"{host}/login")
    driver.find_element(By.NAME, "email").send_keys("user1@example.com")
    driver.find_element(By.NAME, "password").send_keys("1234")
    driver.find_element(By.ID, "submit").click()
    WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.CSS_SELECTOR, 'a[href="/logout"]')))


def wait_for_explore_titles(driver, count):
    """Wait until the explorer reports ``count`` results and return their titles."""
    counter = f"{count} dataset found" if count == 1 else f"{count} datasets found"
    WebDriverWait(driver, 20).until(EC.text_to_be_present_in_element((By.ID, "results_number"), counter))
    cards = driver.find_elements(By.CSS_SELECTOR, "#results > div")
    assert len(cards) == count
    return {card.find_element(By.CSS_SELECTOR, "h3 a").text.strip() for card in cards}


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


def test_f1_upload_page_offers_a_csv_dropzone_to_logged_in_users():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        log_in(driver, host)
        driver.get(f"{host}/f1_dataset/upload")

        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.ID, "f1Dropzone")))
        assert "F1 dataset" in driver.find_element(By.CSS_SELECTOR, "h1").text
        # Dropzone adds a hidden file input that only takes CSV files.
        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'input.dz-hidden-input[accept=".csv"]'))
        )
    finally:
        close_driver(driver)


def test_f1_dataset_page_shows_its_metrics_and_races():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/doi/{EUROPE_DOI}/")

        metrics = WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.ID, "f1_metrics"))).text
        assert "Charles Leclerc" in metrics
        assert "Italia, Mónaco" in metrics
        assert "Red flag" in metrics

        races = driver.find_element(By.ID, "f1_races").text
        assert "Gran Premio de Mónaco (2024)" in races
        assert "Gran Premio de Italia (2024)" in races
        assert "europa_2024.csv" in driver.page_source
    finally:
        close_driver(driver)


def test_explore_filters_by_dataset_type_and_by_f1_metrics():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/explore")
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.ID, "query")))

        Select(driver.find_element(By.ID, "dataset_type")).select_by_value("f1")
        assert wait_for_explore_titles(driver, len(SEEDED_F1_TITLES)) == SEEDED_F1_TITLES

        # The F1 filters only show once the F1 type is selected.
        rain = WebDriverWait(driver, 15).until(EC.visibility_of_element_located((By.ID, "f1_rain")))
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", rain)
        rain.click()
        assert wait_for_explore_titles(driver, 1) == {RAIN_TITLE}
    finally:
        close_driver(driver)
