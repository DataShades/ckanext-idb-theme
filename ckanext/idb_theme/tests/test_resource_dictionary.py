"""Downloading a resource data dictionary as a CSV file."""

from __future__ import annotations

import csv
import io
from typing import Any

import pytest

import ckan.plugins.toolkit as tk
from ckan.tests import factories

import ckanext.datastore.tests.helpers as datastore_test_helpers

from ckanext.idb_theme import views

pytestmark = [
    pytest.mark.ckan_config("ckan.plugins", "datastore scheming_datasets theming idb_theme"),
    pytest.mark.ckan_config("ckan.ui.theme", "idb"),
    pytest.mark.usefixtures("with_plugins"),
]


@pytest.fixture
def clean_datastore(clean_db: Any):
    """Drop the DataStore tables between tests."""
    engine = datastore_test_helpers.db.get_write_engine()
    datastore_test_helpers.rebuild_all_dbs(
        datastore_test_helpers.orm.scoped_session(datastore_test_helpers.orm.sessionmaker(bind=engine))
    )


@pytest.fixture(autouse=True)
def _clean(clean_datastore: Any):
    """Every test in this module starts with an empty database."""


@pytest.fixture
def resource() -> dict[str, Any]:
    dataset = factories.Dataset()
    return factories.Resource(package_id=dataset["id"], name="population.csv", url="")


def _fields() -> list[dict[str, Any]]:
    return [
        {"id": "_id", "type": "int", "info": {}},
        {
            "id": "country",
            "type": "text",
            "info": {"notes": {"en": "Country name"}},
        },
        {"id": "year", "type": "numeric", "info": {"label": "Reference year"}},
    ]


def _download_url(resource: dict[str, Any]) -> str:
    return tk.url_for(
        "idb_theme.resource_dictionary_download",
        id=resource["package_id"],
        resource_id=resource["id"],
    )


def _create_datastore_resource() -> tuple[dict[str, Any], dict[str, Any]]:
    dataset = factories.Dataset()
    resource = factories.Resource(package_id=dataset["id"], name="population.csv", url="")
    tk.get_action("datastore_create")(
        {"ignore_auth": True},
        {
            "resource_id": resource["id"],
            "force": True,
            "records": [{"country": "Armenia", "year": 2024}],
        },
    )
    return dataset, resource


def test_download_returns_the_dictionary_as_csv(app: Any, resource: dict[str, Any], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(views, "_dictionary_fields", lambda resource_id: _fields())

    response = app.get(_download_url(resource))

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/csv")
    assert 'filename="population-data-dictionary.csv"' in response.headers["Content-Disposition"]

    rows = list(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))
    assert rows == [
        ["Variable", "Type", "Description"],
        ["country", "TEXT", "Country name"],
        ["year", "NUMERIC", "Reference year"],
    ]


def test_description_falls_back_to_the_label(app: Any, resource: dict[str, Any], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(views, "_dictionary_fields", lambda resource_id: _fields())

    rows = list(csv.reader(io.StringIO(app.get(_download_url(resource)).text.lstrip("\ufeff"))))

    assert rows[2] == ["year", "NUMERIC", "Reference year"]


def test_unknown_resource_returns_404(app: Any, resource: dict[str, Any]):
    response = app.get(
        tk.url_for(
            "idb_theme.resource_dictionary_download",
            id=resource["package_id"],
            resource_id="missing-resource",
        )
    )

    assert response.status_code == 404


def test_resource_without_dictionary_returns_404(app: Any, resource: dict[str, Any], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(views, "_dictionary_fields", lambda resource_id: [])

    response = app.get(_download_url(resource))

    assert response.status_code == 404


def test_download_reads_the_real_datastore_dictionary(app: Any):
    _, resource = _create_datastore_resource()

    response = app.get(_download_url(resource))

    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))
    assert rows[0] == ["Variable", "Type", "Description"]
    exported = {row[0]: row[1] for row in rows[1:]}
    assert set(exported) == {"country", "year"}
    assert exported["country"] == "TEXT"


def test_resource_page_shows_the_download_button(app: Any):
    dataset, resource = _create_datastore_resource()

    response = app.get(
        tk.url_for(
            "dataset_resource.read",
            id=dataset["name"],
            resource_id=resource["id"],
        )
    )

    assert response.status_code == 200
    assert "Download dictionary" in response.text
    assert 'class="btn btn-outline-primary btn-sm data-dictionary-download"' in response.text
    assert "offcanvas-header-actions" in response.text
    assert (
        tk.url_for(
            "idb_theme.resource_dictionary_download",
            id=dataset["name"],
            resource_id=resource["id"],
        )
        in response.text
    )
