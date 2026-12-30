"""Tests for the dataset change-history HTMX panel helpers and templates."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import ckan.plugins.toolkit as tk
from ckan.tests import factories
from ckan.tests.helpers import call_action

from ckanext.idb_theme import helpers

THEME_PLUGINS = "theming idb_theme activity"


@pytest.fixture
def activity_db(with_plugins, clean_db, migrate_db_for):
    migrate_db_for("activity")


@pytest.mark.ckan_config("ckan.plugins", THEME_PLUGINS)
@pytest.mark.ckan_config("ckan.ui.theme", "idb")
@pytest.mark.usefixtures("with_plugins")
class TestPackageActivity:
    @pytest.mark.usefixtures("activity_db")
    def test_default_limit(self, app):
        pkg = {"id": "pkg-1", "name": "demo-dataset"}
        with app.flask_app.test_request_context():
            panel = helpers.idb_theme_package_activity(pkg, limit=9, offset=0)

        assert panel["limit"] == 9
        assert panel["offset"] == 0
        assert panel["limit_options"] == helpers.ACTIVITY_LIMIT_OPTIONS

    @pytest.mark.usefixtures("activity_db")
    def test_unknown_limit_falls_back(self, app):
        pkg = {"id": "pkg-1", "name": "demo-dataset"}
        with app.flask_app.test_request_context():
            panel = helpers.idb_theme_package_activity(pkg, limit=99, offset=0)

        assert panel["limit"] == helpers.DEFAULT_ACTIVITY_LIMIT

    @pytest.mark.usefixtures("activity_db")
    def test_unknown_activity_type_cleared(self, app):
        pkg = {"id": "pkg-1", "name": "demo-dataset"}
        with app.flask_app.test_request_context():
            panel = helpers.idb_theme_package_activity(
                pkg, activity_type="not-a-type", limit=9, offset=0
            )

        assert panel["activity_type"] == ""

    def test_activity_type_options_non_empty(self):
        options = helpers.idb_theme_activity_type_options()
        assert options
        assert any(option["value"] == "changed package" for option in options)

    def test_user_initials_from_fullname(self):
        class FakeUser:
            fullname = "Veneri Guarch, Federico Alejandro"
            name = "fedeveneri"

        with patch.object(helpers.model.User, "get", return_value=FakeUser()):
            assert helpers.idb_theme_user_initials("user-1") == "VA"

    def test_user_initials_from_name_when_no_fullname(self):
        class FakeUser:
            fullname = ""
            name = "fedeveneri"

        with patch.object(helpers.model.User, "get", return_value=FakeUser()):
            assert helpers.idb_theme_user_initials("user-1") == "FE"

    def test_activity_item_html_wraps_body_beside_avatar(self):
        item = (
            '<li class="item changed-package">'
            '<span class="fa-stack fa-lg">'
            '<i class="fa fa-circle fa-stack-2x icon"></i>'
            '<i class="fa fa-sitemap fa-stack-1x fa-inverse"></i>'
            "</span>"
            '<span>Actor</span> updated the dataset <span class="dataset">Demo | 2025</span>'
            "<br />"
            '<span class="date">2 days ago &nbsp;|&nbsp; <a href="/dataset/1/history/2">View this version</a>'
            ' &nbsp;|&nbsp; <a href="/dataset/changes/2">Changes</a></span>'
            "</li>"
        )

        html = str(helpers.idb_theme_activity_item_html(item, "VA"))

        assert '<span class="change-history-avatar" aria-hidden="true">VA</span>' in html
        assert '<span class="change-history-body">' in html
        assert 'class="fa-stack' not in html
        assert html.index("change-history-avatar") < html.index("change-history-body")
        assert "Demo | 2025" in html
        assert "&nbsp;|&nbsp;" not in html
        assert 'href="/dataset/1/history/2">View this version</a>' in html
        assert 'href="/dataset/changes/2">Changes</a>' in html
        assert html.strip().endswith("</li>")

    def test_activity_item_html_handles_backslashes_nbsp_and_hide_changes(self):
        nbsp_run = "\xa0" * 30
        item = (
            '<li class="item changed-package">'
            '<span class="fa-stack fa-lg"></span>'
            '<span>Actor</span> updated'
            f'<span class="date">2 days ago{nbsp_run}'
            ' &nbsp;|&nbsp; <a href="/dataset/1/history/2">View this version</a>'
            ' &nbsp;|&nbsp; <a href="/dataset/changes/2">Changes</a></span>'
            "</li>"
        )

        html = str(helpers.idb_theme_activity_item_html(item, r"\1", hide_changes=True))

        assert r">\1</span>" in html
        assert "View this version" in html
        assert "Changes" not in html
        assert "&nbsp;|&nbsp;" not in html

    @pytest.mark.usefixtures("activity_db")
    def test_change_history_stream_shows_detail_links_only_when_authorized(self, app):
        sysadmin = factories.SysadminWithToken()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(title="Change History Demo", user=sysadmin)
        call_action("package_patch", context, id=dataset["id"], title="Change History Demo v2")
        activities = call_action("package_activity_list", context, id=dataset["id"])
        changed = next(item for item in activities if item["activity_type"] == "changed package")
        created = next(item for item in activities if item["activity_type"] == "new package")

        anon_html = app.get(f"/idb-theme/dataset/{dataset['name']}/activity").body
        assert "View this version" not in anon_html
        assert f"/dataset/{dataset['id']}/history/{changed['id']}" not in anon_html
        assert f"/dataset/changes/{changed['id']}" not in anon_html

        admin_html = app.get(
            f"/idb-theme/dataset/{dataset['name']}/activity",
            headers={"Authorization": sysadmin["token"]},
        ).body
        assert f"/dataset/{dataset['id']}/history/{changed['id']}" in admin_html
        assert f"/dataset/changes/{changed['id']}" in admin_html
        assert f"/dataset/{dataset['id']}/history/{created['id']}" in admin_html
        assert "&nbsp;|&nbsp;" not in admin_html

    @pytest.mark.usefixtures("activity_db")
    def test_change_history_hides_changes_link_when_no_earlier_package_snapshot_exists(self, app):
        from ckan import model

        from ckanext.activity.model.activity import Activity

        sysadmin = factories.SysadminWithToken()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(title="Pruned History Demo", user=sysadmin)
        call_action("package_patch", context, id=dataset["id"], title="Pruned History Demo v2")
        activities = call_action("package_activity_list", context, id=dataset["id"])
        created = next(item for item in activities if item["activity_type"] == "new package")
        changed = next(item for item in activities if item["activity_type"] == "changed package")

        # Simulate older history pruned so only the changed package activity remains
        model.Session.query(Activity).filter(Activity.id == created["id"]).delete()
        model.Session.commit()

        admin_html = app.get(
            f"/idb-theme/dataset/{dataset['name']}/activity",
            headers={"Authorization": sysadmin["token"]},
        ).body
        assert f"/dataset/{dataset['id']}/history/{changed['id']}" in admin_html
        assert f"/dataset/changes/{changed['id']}" not in admin_html

    @pytest.mark.usefixtures("activity_db")
    def test_package_activity_endpoint_returns_403_when_unauthorized(self, app):
        dataset = factories.Dataset()
        calls = []

        def fake_check(action, context, data_dict=None):
            calls.append((action, data_dict))
            if action == "package_activity_list":
                raise tk.NotAuthorized

        with patch.object(tk, "check_access", side_effect=fake_check):
            app.get(f"/idb-theme/dataset/{dataset['name']}/activity", status=403)

        assert ("package_activity_list", {"id": dataset["id"]}) in calls

    @pytest.mark.usefixtures("activity_db")
    def test_archive_resources_list_links_to_resource_history_and_hides_unreadable(self, app, monkeypatch):
        from ckan import model

        sysadmin = factories.Sysadmin()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(user=sysadmin)
        open_res = factories.Resource(
            package_id=dataset["id"],
            name="Open File",
            url="https://example.org/open.csv",
            datastore_active=True,
            user=sysadmin,
        )
        open_res["has_views"] = True
        restricted_res = factories.Resource(
            package_id=dataset["id"],
            name="Restricted Active",
            url="https://example.org/secret.csv",
            user=sysadmin,
        )
        purged_res = {
            "id": "purged-hidden-id",
            "name": "Purged Secret",
            "format": "CSV",
            "url": "",
            "url_type": "upload",
        }
        pkg = call_action("package_show", context, id=dataset["id"])
        pkg["resources"] = [open_res, restricted_res, purged_res]
        activity_id = call_action("package_activity_list", context, id=dataset["id"])[0]["id"]

        original_check = tk.h.check_access

        def deny_restricted(action, data_dict=None):
            if action == "resource_show" and (data_dict or {}).get("id") == restricted_res["id"]:
                return False
            if action == "sysadmin":
                return False
            return original_check(action, data_dict)

        monkeypatch.setattr(helpers.tk.h, "check_access", deny_restricted)

        with app.flask_app.test_request_context(f"/dataset/{pkg['name']}/history/{activity_id}"):
            tk.login_user(model.User.get(sysadmin["id"]))
            tk.request.view_args = {"id": pkg["name"], "activity_id": activity_id}
            html = tk.render(
                "package/snippets/resources_list.html",
                extra_vars={"pkg": pkg, "resources": pkg["resources"], "is_activity_archive": True},
            )

        assert f"/dataset/{pkg['id']}/resources/{open_res['id']}/history/{activity_id}" in html
        assert "More information" in html
        assert ">Preview<" not in html
        assert "Restricted Active" in html
        assert f"/dataset/{pkg['id']}/resources/{restricted_res['id']}/history/{activity_id}" not in html
        assert "https://example.org/secret.csv" not in html
        assert "Purged Secret" in html
        assert f"/dataset/{pkg['id']}/resources/{purged_res['id']}/history/{activity_id}" not in html
        assert "Data Dictionary" not in html
        assert "DataStore" not in html

    @pytest.mark.usefixtures("activity_db")
    def test_editor_without_resource_show_keeps_edit_link_in_resource_item(self, app, monkeypatch):
        from ckan import model

        sysadmin = factories.Sysadmin()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(user=sysadmin)
        restricted_res = factories.Resource(
            package_id=dataset["id"], name="Editable Restricted", url="", url_type="upload", user=sysadmin
        )
        pkg = call_action("package_show", context, id=dataset["id"])

        monkeypatch.setattr(
            helpers.tk.h,
            "check_access",
            lambda action, data_dict=None: action != "resource_show",
        )

        with app.flask_app.test_request_context(f"/dataset/resources/{pkg['name']}"):
            tk.login_user(model.User.get(sysadmin["id"]))
            html = tk.render(
                "package/snippets/resource_item.html",
                extra_vars={
                    "pkg": pkg,
                    "res": restricted_res,
                    "can_edit": True,
                    "url_is_edit": True,
                },
            )

        assert f"/dataset/{pkg['name']}/resource/{restricted_res['id']}/edit" in html

    @pytest.mark.usefixtures("activity_db")
    def test_archive_resources_sidebar_links_to_resource_history_and_hides_unreadable(self, app, monkeypatch):
        from ckan import model

        sysadmin = factories.Sysadmin()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(user=sysadmin)
        open_res = factories.Resource(
            package_id=dataset["id"], name="Open File", url="https://example.org/open.csv", user=sysadmin
        )
        sibling_res = factories.Resource(
            package_id=dataset["id"], name="Sibling File", url="https://example.org/sib.csv", user=sysadmin
        )
        hidden_res = {
            "id": "purged-hidden-id",
            "name": "Purged Secret",
            "format": "CSV",
            "url": "",
            "url_type": "upload",
        }
        pkg = call_action("package_show", context, id=dataset["id"])
        pkg["resources"] = [open_res, sibling_res, hidden_res]
        activity_id = call_action("package_activity_list", context, id=dataset["id"])[0]["id"]

        original_check = tk.h.check_access
        monkeypatch.setattr(
            helpers.tk.h,
            "check_access",
            lambda action, data_dict=None: False if action == "sysadmin" else original_check(action, data_dict),
        )

        with app.flask_app.test_request_context(
            f"/dataset/{pkg['name']}/resources/{open_res['id']}/history/{activity_id}"
        ):
            tk.login_user(model.User.get(sysadmin["id"]))
            tk.request.view_args = {"id": pkg["name"], "resource_id": open_res["id"], "activity_id": activity_id}
            html = tk.render(
                "package/snippets/resources.html",
                extra_vars={"pkg": pkg, "active": open_res["id"], "action": "read", "is_activity_archive": True},
            )

        assert f"/dataset/{pkg['id']}/resources/{sibling_res['id']}/history/{activity_id}" in html
        assert "Purged Secret" in html
        assert f"/dataset/{pkg['id']}/resources/{hidden_res['id']}/history/{activity_id}" not in html
        assert "Edit resource" not in html

    @pytest.mark.usefixtures("activity_db")
    def test_changes_page_renders_back_form_and_metadata_toggle(self, app):
        sysadmin = factories.SysadminWithToken()
        context = {"user": sysadmin["name"]}
        dataset = factories.Dataset(title="Changes Page Demo", user=sysadmin)
        call_action("package_patch", context, id=dataset["id"], title="Changes Page Demo v2")
        activities = call_action("package_activity_list", context, id=dataset["id"])
        changed = next(item for item in activities if item["activity_type"] == "changed package")

        html = app.get(
            f"/dataset/changes/{changed['id']}",
            headers={"Authorization": sysadmin["token"]},
        ).body

        assert "changes-page__back-link" in html
        assert f'href="/dataset/{dataset["name"]}"' in html
        assert "form-page-toolbar" in html
        assert 'id="range_form"' in html
        assert 'data-module="select-switch"' in html
        assert 'name="old_id"' in html
        assert 'name="new_id"' in html
        assert 'data-module="idb-select"' in html
        assert 'id="metadata_button"' in html
        assert 'data-module="metadata-button"' in html
        assert 'aria-expanded="false"' in html
        assert "change-item" in html
        assert "updated the dataset:" in html


@pytest.mark.ckan_config("ckan.plugins", f"scheming_datasets {THEME_PLUGINS}")
@pytest.mark.ckan_config("scheming.dataset_schemas", "ckanext.scheming:ckan_dataset.yaml")
@pytest.mark.ckan_config("ckan.ui.theme", "idb")
@pytest.mark.usefixtures("activity_db")
class TestPackageHistoryPages:
    def test_resource_history_page_hides_manage_button(self, app):
        sysadmin = factories.SysadminWithToken()
        context = {"user": sysadmin["name"]}
        org = factories.Organization(user=sysadmin)
        dataset = factories.Dataset(owner_org=org["id"], user=sysadmin)
        resource = factories.Resource(
            package_id=dataset["id"], name="Archived File", url="https://example.org/archived.csv", user=sysadmin
        )
        activity_id = call_action("package_activity_list", context, id=dataset["id"])[0]["id"]

        page = app.get(
            f"/dataset/{dataset['name']}/resources/{resource['id']}/history/{activity_id}",
            headers={"Authorization": sysadmin["token"]},
        ).body

        assert "Archived File" in page
        assert f"/dataset/{dataset['name']}/resource/{resource['id']}/edit" not in page
        assert "View data dictionary" not in page

    def test_package_history_page_links_resources_to_archive_not_live(self, app, monkeypatch):
        monkeypatch.setitem(tk.h, "iadb_iar_fluent_get_value", lambda value, lang=None: value or "")
        sysadmin = factories.SysadminWithToken()
        context = {"user": sysadmin["name"]}
        org = factories.Organization(user=sysadmin)
        dataset = factories.Dataset(owner_org=org["id"], user=sysadmin)
        resource = factories.Resource(
            package_id=dataset["id"], name="Historical CSV", url="https://example.org/hist.csv", user=sysadmin
        )
        activity_id = call_action("package_activity_list", context, id=dataset["id"])[0]["id"]

        page = app.get(
            f"/dataset/{dataset['name']}/history/{activity_id}",
            headers={"Authorization": sysadmin["token"]},
        ).body

        assert f"/dataset/{dataset['id']}/resources/{resource['id']}/history/{activity_id}" in page
        assert "Data Dictionary" not in page
        assert "DataStore" not in page

    def test_dataset_card_handles_api_shaped_vocabulary_dicts_in_archive_snapshots(self, app, monkeypatch):
        """Old activity snapshots saved via API store vocabulary fields as lists of {id, label} dicts."""
        monkeypatch.setattr(
            helpers,
            "_field_choices",
            lambda _dataset_type, field_name: (
                [{"value": "INS", "label": {"en": "Institutional", "es": "Institucional"}}]
                if field_name == "gov_category"
                else [{"value": "t1", "label": {"en": "Education", "es": "Educacion"}}]
            ),
        )
        snapshot = {
            "id": "pkg-1",
            "name": "api-snapshot-demo",
            "type": "dataset",
            "title": "API Snapshot",
            "notes": "",
            "gov_category": [{"id": "INS", "label": {"en": "Institutional", "pt": "Institucional"}}],
            "theme": [
                {"id": "t1", "label": {"en": "Education"}},
                {"id": "legacy-code", "label": {"en": "Legacy Theme", "pt": "Tema Legado"}},
                {"id": "empty-label-code", "label": {}},
            ],
            "unitResponsible": [{"id": "u1", "label": {"en": "Unit A"}}],
            "spatial_coverage": [{"id": "c1", "label": {"en": "Peru"}}],
            "resources": [],
            "tags": [],
        }

        with app.flask_app.test_request_context("/"):
            card = helpers.idb_theme_dataset_card(snapshot)

        assert card["governance"] == "Institutional"
        assert card["themes"] == ["Education", "Legacy Theme", "empty-label-code"]
        assert card["units"] == ["Unit A"]
        assert card["countries"] == ["Peru"]

        with app.flask_app.test_request_context("/", environ_base={"CKAN_LANG": "pt_BR"}):
            pt_labels = helpers._vocab_labels(snapshot, "theme", "pt_BR")
        assert "Tema Legado" in pt_labels
