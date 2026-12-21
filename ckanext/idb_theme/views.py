from __future__ import annotations

import csv
import io
import re
from typing import Any

from flask import Blueprint, Response

import ckan.plugins.toolkit as tk
from ckan import types
from ckan.common import current_user
from ckan.lib import i18n
from ckan.plugins import plugin_loaded

__all__ = ["bp"]

bp = Blueprint("idb_theme", __name__, url_prefix="/idb-theme")


# Temporary hotfix for https://github.com/ckan/ckan/pull/9394.
def _follow_group(id: str, *, is_organization: bool, follow: bool) -> str:
    group_type = "organization" if is_organization else "group"
    data_dict = {
        "id": id,
        "include_datasets": True,
        "include_users": False,
    }
    if not follow:
        data_dict["include_followers"] = True

    extra_vars = {
        "current_user": current_user,
        "show_nums": True,
    }

    try:
        action = "organization_show" if is_organization else "group_show"
        group_dict = tk.get_action(action)({}, data_dict)
    except (tk.ObjectNotFound, tk.NotAuthorized):
        msg = tk._(f"{group_type} not found or you have no permission to view it")
        tk.abort(404, msg)

    error_message = ""
    try:
        if follow:
            tk.get_action("follow_group")({}, {"id": id})
            extra_vars["am_following"] = True
        else:
            tk.get_action("unfollow_group")({}, {"id": id})
            extra_vars["am_following"] = False
    except tk.ValidationError as error:
        error_message = error.error_summary

    extra_vars["error_message"] = error_message

    if is_organization:
        extra_vars["organization"] = group_dict
        # the banner of the unit page is the block the follow action belongs to
        extra_vars["banner"] = True
        return tk.render("organization/snippets/info.html", extra_vars)

    extra_vars["group"] = group_dict
    return tk.render("group/snippets/info.html", extra_vars)


@bp.get("/home/highlights")
def home_highlights() -> str:
    """Render the Explore Highlights homepage section for the chosen sort."""
    return tk.render("home/snippets/highlights.html", {"sort": tk.request.args.get("sort")})


@bp.get("/dataset/<id>/resources")
def package_resources(id: str) -> str:
    """Render the HTMX resources panel for a dataset (sorted, offset/limit page)."""
    try:
        pkg = tk.get_action("package_show")(
            {"user": current_user.name, "auth_user_obj": current_user},
            {"id": id},
        )
    except (tk.ObjectNotFound, tk.NotAuthorized):
        tk.abort(404, tk._("Dataset not found"))

    return tk.render(
        "package/snippets/resources_panel.html",
        {
            "pkg": pkg,
            "sort": tk.request.args.get("sort"),
            "limit": tk.request.args.get("limit", type=int),
            "offset": tk.request.args.get("offset", type=int),
            "q": tk.request.args.get("q"),
        },
    )


def _localized(value: Any) -> str:
    """Pick the current-language variant of a possibly translated value."""
    if isinstance(value, dict):
        language = i18n.get_lang() or "en"
        return (
            value.get(language)
            or value.get(language.split("_")[0])
            or next((item for item in value.values() if item), "")
        )
    return value or ""


def _dictionary_fields(resource_id: str) -> list[dict[str, Any]]:
    """Return the DataStore field definitions (data dictionary) of a resource."""
    if not plugin_loaded("datastore"):
        return []

    try:
        return tk.get_action("datastore_info")(
            {},
            {
                "id": resource_id,
                "include_meta": False,
                "include_fields_schema": False,
            },
        )["fields"]
    except (tk.ObjectNotFound, tk.NotAuthorized):
        return []


def _dictionary_filename(resource: dict[str, Any]) -> str:
    """Build a safe, human-readable CSV filename for the data dictionary."""
    name = str(resource.get("name") or resource.get("id") or "")
    stem = name.rsplit(".", 1)[0] if "." in name else name
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-._")
    return f"{slug or 'resource'}-data-dictionary.csv"


@bp.get("/dataset/<id>/resource/<resource_id>/dictionary.csv")
def resource_dictionary_download(id: str, resource_id: str) -> Response:
    """Download the data dictionary of a resource as a CSV file."""
    context = types.Context({"user": current_user.name, "auth_user_obj": current_user})
    try:
        pkg = tk.get_action("package_show")(context, {"id": id})
    except (tk.ObjectNotFound, tk.NotAuthorized):
        tk.abort(404, tk._("Dataset not found"))

    resource = next(
        (item for item in pkg.get("resources", []) if item.get("id") == resource_id),
        None,
    )
    if resource is None:
        tk.abort(404, tk._("Resource not found"))

    fields = [field for field in _dictionary_fields(resource_id) if not field.get("id", "").startswith("_")]
    if not fields:
        tk.abort(404, tk._("Data dictionary not found"))

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([tk._("Variable"), tk._("Type"), tk._("Description")])
    for field in fields:
        info = field.get("info") or {}
        description = _localized(tk.h.get_translated(info, "notes")) or _localized(tk.h.get_translated(info, "label"))
        writer.writerow(
            [
                field.get("id", ""),
                (field.get("type") or "").upper(),
                description,
            ]
        )

    return Response(
        # BOM keeps non-ASCII characters readable when the file is opened in Excel
        "\ufeff" + buffer.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{_dictionary_filename(resource)}"',
            "Cache-Control": "no-store",
        },
    )


@bp.get("/dataset/<id>/activity")
def package_activity(id: str) -> str:
    """Render the HTMX change-history panel for a dataset."""
    context: types.Context = {"user": current_user.name, "auth_user_obj": current_user}
    try:
        pkg = tk.get_action("package_show")(context, {"id": id})
    except (tk.ObjectNotFound, tk.NotAuthorized):
        tk.abort(404, tk._("Dataset not found"))

    if plugin_loaded("activity"):
        try:
            tk.check_access("package_activity_list", tk.fresh_context(context), {"id": pkg["id"]})
        except tk.ObjectNotFound:
            tk.abort(404, tk._("Dataset not found"))
        except tk.NotAuthorized:
            tk.abort(403, tk._("Not authorized to view dataset activity"))

    return tk.render(
        "package/snippets/change_history_panel.html",
        {
            "pkg": pkg,
            "activity_type": tk.request.args.get("activity_type"),
            "limit": tk.request.args.get("limit", type=int),
            "offset": tk.request.args.get("offset", type=int),
        },
    )


@bp.post("/group/follow/<id>")
def group_follow(id: str) -> str:
    return _follow_group(id, is_organization=False, follow=True)


@bp.post("/group/unfollow/<id>")
def group_unfollow(id: str) -> str:
    return _follow_group(id, is_organization=False, follow=False)


@bp.post("/organization/follow/<id>")
def organization_follow(id: str) -> str:
    return _follow_group(id, is_organization=True, follow=True)


@bp.post("/organization/unfollow/<id>")
def organization_unfollow(id: str) -> str:
    return _follow_group(id, is_organization=True, follow=False)
