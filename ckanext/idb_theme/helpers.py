from __future__ import annotations

import datetime
import math
import re
from collections.abc import Hashable
from typing import Any

import sqlalchemy as sa
from flask import has_request_context
from markupsafe import Markup, escape

import ckan.plugins as p
import ckan.plugins.toolkit as tk
from ckan import model
from ckan.common import _
from ckan.types import Context

from . import config

INFO_GRAPH_COUNTRY_FACET = "vocab_iadb_iar_spatial_coverage"
INFO_GRAPH_GOV_CATEGORY_FACET = "vocab_iadb_iar_gov_category"
INFO_GRAPH_GOV_CATEGORY_FIELD = "gov_category"
INFO_GRAPH_INSTITUTIONAL_CODE = "INS"
HOME_THEME_FACET = "vocab_iadb_iar_theme"

# Sort options of the Explore Highlights section and the Datasets page
DATASET_SORTS = {
    "data": "temporal_end desc, temporal_start desc, metadata_modified desc",
    "downloads": "downloads_sort desc, metadata_modified desc",
    "created": "metadata_created desc",
    "modified": "metadata_modified desc",
}
DEFAULT_DATASET_SORT = "modified"
# Default of the Datasets page: without a search term every score is equal, so
# it falls back to the most recently updated first
DATASETS_PAGE_SORT = "score desc, metadata_modified desc"

# The highlighted texts of a Datasets page result, by per-language index field,
# and the marks around the search words in them: private-use characters, which
# never occur in dataset texts
HIGHLIGHT_KEY = "highlight"
HIGHLIGHT_START = "\ue000"
HIGHLIGHT_END = "\ue001"
SEARCH_CARD_RESOURCES = 3
CARD_TITLE_LENGTH = 80
# a title this much longer is shown whole, as by the `truncate` template filter
CARD_TITLE_LEEWAY = 5
CARD_DESCRIPTION_LENGTH = 180
# characters kept before the first marked word of a long description
CARD_DESCRIPTION_LEAD = 60
SEARCH_OPERATORS = {"AND", "OR", "NOT", "TO"}
ELLIPSIS = "..."

# "Items per page" options of the Datasets page, the first one is the default.
# The parameter starts with "_", so the dataset search view does not treat it
# as a facet filter.
DATASETS_PER_PAGE_OPTIONS = [8, 16, 24, 48]
DATASETS_PER_PAGE_PARAM = "_per_page"

# Dataset resource list (HTMX panel on the dataset read page).
RESOURCE_LIMIT_OPTIONS = [4, 8, 12, 24]
DEFAULT_RESOURCE_LIMIT = RESOURCE_LIMIT_OPTIONS[0]
# The order the user saved with "Reorder resources" comes first by default.
RESOURCE_CUSTOM_SORT = "order"
DEFAULT_RESOURCE_SORT = RESOURCE_CUSTOM_SORT
RESOURCE_SORT_PARAM = "sort"
RESOURCE_LIMIT_PARAM = "limit"
RESOURCE_OFFSET_PARAM = "offset"
RESOURCE_Q_PARAM = "q"

# Dataset change-history offcanvas (HTMX panel on the dataset read page).
ACTIVITY_LIMIT_OPTIONS = [9, 18, 27, 45]
DEFAULT_ACTIVITY_LIMIT = ACTIVITY_LIMIT_OPTIONS[0]
ACTIVITY_TYPE_PARAM = "activity_type"
ACTIVITY_LIMIT_PARAM = "limit"
ACTIVITY_OFFSET_PARAM = "offset"
PACKAGE_SNAPSHOT_ACTIVITY_TYPES = ("new package", "changed package", "deleted package")
RESOURCE_VIEW_ACTIVITY_TYPES = ("new resource view", "changed resource view", "deleted resource view")

# Solr fields of the advanced search dropdowns. The composite search plugin
# must treat them as keywords (`ckanext.composite_search.plugin.default.keyword_fields`).
ADVANCED_SEARCH_ORGANIZATION_FIELD = "organization"
ADVANCED_SEARCH_FORMAT_FIELD = "res_format"
ADVANCED_SEARCH_LICENSE_FIELD = "vocab_license"
ADVANCED_SEARCH_TAGS_FIELD = "extras_tags_translated"
# the option name has a typo in ckanext-resource-indexer itself
ADVANCED_SEARCH_ATTACHMENTS_FIELD_OPTION = "ckanext.resource_indexer.index_field"


def idb_theme_default_collapsed(facet_name: str):
    """Check whether the facet with the given name should be collapsed by default."""
    return facet_name in config.collapsed_facets()


def idb_theme_facet_details(facet_name: str) -> dict[str, Any]:
    """Get the details of a filter of the search facets panel.

    tooltip     - the text of the info icon next to the filter title.
    long        - only the first values are shown, with a "View all" link.
    view_all    - the "View all" link text, with the `{num}` placeholder.
    search      - the placeholder of the field that filters the values, or
                  an empty string when the filter has no search field.
    sort_by_name - the values are sorted by name instead of the count.
    """
    details: dict[str, dict[str, Any]] = {
        "vocab_iadb_iar_coverage": {
            "tooltip": _("Countries covered within the dataset, including the 26 IDB borrowing member countries."),
        },
        "vocab_iadb_iar_dataset_type": {
            "tooltip": _("The type of data asset, for example a dataset or a geospatial dataset."),
        },
        "vocab_iadb_iar_region": {
            "tooltip": _("The world regions covered by the dataset, based on its countries."),
            "sort_by_name": True,
        },
        "vocab_iadb_iar_spatial_coverage": {
            "tooltip": _("The countries covered by the dataset."),
            "long": True,
            "view_all": _("View all {num} countries"),
            "search": _("Search countries"),
            "sort_by_name": True,
        },
        "temporal_coverage": {
            "tooltip": _("Time period covered by the dataset, as defined by the years represented in the data."),
        },
        "vocab_iadb_iar_theme": {
            "tooltip": _("The main topics of the dataset."),
            "long": True,
            "view_all": _("View all {num} themes"),
            "search": _("Search themes"),
        },
        "tags": {
            "tooltip": _("Keywords or terms that describe the dataset’s content and subject matter."),
            "long": True,
            "view_all": _("View all {num} tags"),
            "search": _("Search tags"),
        },
        "groups": {
            "tooltip": _("Groups of related datasets with a shared initiative, project or methodology."),
            "long": True,
            "view_all": _("View all {num} Data Projects"),
        },
        "organization": {
            "tooltip": _("The IDB division or unit responsible for the dataset."),
        },
        "vocab_iadb_iar_gov_category": {
            "tooltip": _("The governance and documentation requirements that apply to the dataset."),
        },
        "res_format": {
            "tooltip": _("The file formats of the dataset’s resources, (e.g., CSV, PDF, or DTA)"),
        },
        "vocab_iadb_iar_admin_level": {
            "tooltip": _(
                "Level of geographic detail represented in the dataset (e.g., national, province, municipality)."
            ),
            "sort_by_name": True,
        },
    }

    return {
        "tooltip": "",
        "long": False,
        "view_all": _("View all {num}"),
        "search": "",
        "sort_by_name": False,
        **details.get(facet_name, {}),
    }


def idb_theme_info_graph() -> dict[str, Any]:
    """Get the key numbers of the homepage hero.

    Every metric has a link to the list page with the matching items.
    """
    dataset_type = tk.h.default_package_type()
    group_type = tk.h.default_group_type("group")

    result = tk.get_action("package_search")(
        {"user": tk.current_user.name},
        {
            "rows": 0,
            "facet.field": [INFO_GRAPH_COUNTRY_FACET, INFO_GRAPH_GOV_CATEGORY_FACET],
            "facet.limit": -1,
            "include_private": tk.config.get("ckan.search.default_include_private"),
        },
    )
    facets = result.get("search_facets", {})
    gov_items = facets.get(INFO_GRAPH_GOV_CATEGORY_FACET, {}).get("items", [])
    institutional_count, institutional_value = _institutional_governance_category(gov_items, dataset_type)

    return {
        "metrics": [
            {
                "value": result["count"],
                "label": _("Datasets available"),
                "url": tk.h.url_for(f"{dataset_type}.search"),
            },
            {
                "value": institutional_count,
                "label": _("Institutional datasets"),
                "url": tk.h.url_for(
                    f"{dataset_type}.search",
                    **{INFO_GRAPH_GOV_CATEGORY_FACET: institutional_value},
                ),
            },
            {
                "value": len(facets.get(INFO_GRAPH_COUNTRY_FACET, {}).get("items", [])),
                "label": _("Countries covered"),
                # a portal with a page of all countries links it by chaining the helper
                "url": tk.h.url_for(f"{dataset_type}.search"),
            },
            {
                "value": idb_theme_get_group_count(),
                "label": _("Data projects"),
                "url": tk.h.url_for(f"{group_type}.index"),
            },
        ],
    }


def _institutional_governance_category(items: list[dict[str, Any]], dataset_type: str) -> tuple[int, str]:
    """Get the count and the facet value of the institutional datasets.

    The facet holds the vocabulary label, which depends on the vocabulary source
    and is not translated by the theme. The raw vocabulary code is accepted as
    well, because indexing falls back to it when the choices are unavailable.
    """
    for item in items:
        if item["name"] in _institutional_governance_values(dataset_type):
            return item["count"], item["name"]

    return 0, _vocabulary_value_label(dataset_type, INFO_GRAPH_GOV_CATEGORY_FIELD, INFO_GRAPH_INSTITUTIONAL_CODE)


def _institutional_governance_values(dataset_type: str) -> set[str]:
    """Get every value the institutional governance tier can have in the index."""
    label = _vocabulary_value_label(dataset_type, INFO_GRAPH_GOV_CATEGORY_FIELD, INFO_GRAPH_INSTITUTIONAL_CODE)
    return {label, INFO_GRAPH_INSTITUTIONAL_CODE}


def _vocabulary_value_label(dataset_type: str, field_name: str, value: str) -> str:
    """Resolve the English label the search index stores for a vocabulary value."""
    for choice in _field_choices(dataset_type, field_name):
        if str(choice.get("value")) != value:
            continue

        label = choice.get("label")
        if isinstance(label, dict):
            label = label.get("en") or next(iter(label.values()), "")
        return str(label).strip() if label else value

    return value


def idb_theme_get_group_count(type: str = "group") -> int:
    q = model.Session.query(model.Group).filter(model.Group.type == type).filter(model.Group.state == "active")
    if type == "organization":
        q = q.filter(model.Group.is_organization == True)
    elif type == "group":
        q = q.filter(model.Group.is_organization == False)
    else:
        raise ValueError(f"Invalid group type: {type}")  # noqa: TRY003
    return q.count()


def idb_theme_show_followers_count(num_followers: int) -> bool:
    """Check whether the sidebar follower count should be displayed."""
    return num_followers > 0 or not config.hide_empty_followers()


def idb_theme_group_members(group_id: str) -> list[dict[str, Any]]:
    """Return the members of a group or organization.

    The list feeds the "Members" panel of the group page.

    :param group_id: id or name of the group
    :type group_id: string

    :returns: list of dicts with the ``id``, ``name``, ``display_name``,
        ``initials``, ``image_url`` and ``role`` keys
    :rtype: list
    """
    try:
        members = tk.get_action("member_list")(
            {"user": tk.current_user.name},
            {"id": group_id, "object_type": "user"},
        )
    except (tk.ObjectNotFound, tk.NotAuthorized):
        return []

    result = []
    for user_id, name, role in members:
        user = model.User.get(user_id)
        display_name = (user.display_name or user.name) if user else name
        result.append(
            {
                "id": user_id,
                "name": name,
                "display_name": display_name,
                "initials": _initials(display_name),
                "image_url": user.image_url if user else None,
                "role": role,
            }
        )

    return result


def _initials(name: str) -> str:
    """Return the initials shown instead of the image of a user."""
    words = name.split() or [name]

    if len(words) > 1:
        return (words[0][:1] + words[1][:1]).upper()

    return words[0][:2].upper()


def idb_theme_home_title() -> str:
    """Return the configured browser title for the portal homepage."""
    return config.home_title()


def idb_theme_hide_user_image_upload() -> bool:
    """Check whether user image upload controls should be hidden."""
    return config.hide_user_image_upload()


def idb_theme_current_year() -> int:
    """Return the current year for the footer copyright notice."""
    return datetime.datetime.now(tz=datetime.timezone.utc).date().year


def idb_theme_download_count(pkg: dict[str, Any]) -> int:
    """Return the number of dataset downloads.

    The counter is provided by the ``iadb_iar_tracking`` plugin. Datasets
    without downloads show 0.
    """
    return pkg.get("num_downloads") or 0


def idb_theme_highlights_sort_options() -> list[dict[str, str]]:
    """Return the sort options of the Explore Highlights homepage section."""
    return [
        {"value": "data", "label": _("Most recent data")},
        {"value": "downloads", "label": _("Most downloaded")},
        {"value": "created", "label": _("Most recently added")},
        {"value": "modified", "label": _("Most recently updated")},
    ]


def idb_theme_highlights(sort: str | None = None) -> dict[str, Any]:
    """Get the top datasets of the whole catalog for the Explore Highlights section.

    Unknown sort option names fall back to the default one.
    """
    if sort not in DATASET_SORTS:
        sort = DEFAULT_DATASET_SORT

    result = tk.get_action("package_search")({}, {"rows": 30, "sort": DATASET_SORTS[sort]})
    packages = result["results"]

    # The indexed download counter is refreshed in batches, so it may lag
    # behind the live counters shown on the cards. Re-sort by the live ones;
    # the stable sort keeps the index order for ties.
    if sort == "downloads":
        packages.sort(key=lambda pkg: pkg.get("num_downloads") or 0, reverse=True)

    return {
        "sort": sort,
        "packages": packages,
    }


def idb_theme_dataset_sort_options() -> list[dict[str, str]]:
    """Return the "Order by" options of the Datasets page.

    The values are Solr sort expressions: the dataset search view passes the
    ``sort`` parameter to ``package_search`` as is.
    """
    return [
        {"value": DATASETS_PAGE_SORT, "label": _("Relevance")},
        *(
            {"value": DATASET_SORTS[option["value"]], "label": option["label"]}
            for option in idb_theme_highlights_sort_options()
        ),
    ]


def idb_theme_datasets_per_page(options: list[int] | None = None) -> int:
    """Return the number of datasets per page chosen on the Datasets page.

    ``options`` are the page sizes of the dropdown, the ones of the Datasets
    page by default; other pages, e.g. the Data Projects page of
    ckanext-iadb-iar, set their own. A missing or unknown value falls back to
    the first option, the one the dropdown shows selected.
    """
    options = options or DATASETS_PER_PAGE_OPTIONS
    value = tk.request.args.get(DATASETS_PER_PAGE_PARAM, type=int) if has_request_context() else None

    return value if value in options else options[0]


def idb_theme_datasets_pagination(item_count: int, options: list[int] | None = None) -> dict[str, Any]:
    """Get the pagination of the Datasets page.

    The page size is chosen by the user, while the ``Page`` object of the
    dataset search view is built with ``ckan.datasets_per_page``, so the
    numbers are computed here from the request. ``options`` are the page
    sizes of the dropdown, see `idb_theme_datasets_per_page`.
    """
    options = options or DATASETS_PER_PAGE_OPTIONS
    per_page = idb_theme_datasets_per_page(options)
    page = tk.h.get_page_number(tk.request.args)
    last_page = max(math.ceil(item_count / per_page), 1)

    def url(number: int) -> str:
        return tk.h.add_url_param(new_params={"page": number})

    return {
        "param": DATASETS_PER_PAGE_PARAM,
        "per_page": per_page,
        "per_page_options": options,
        "item_count": item_count,
        "page": page,
        "last_page": last_page,
        "first_item": min((page - 1) * per_page + 1, item_count),
        "last_item": min(page * per_page, item_count),
        "first_url": url(1) if page > 1 else None,
        "previous_url": url(min(page, last_page + 1) - 1) if page > 1 else None,
        "next_url": url(page + 1) if page < last_page else None,
        "last_url": url(last_page) if page < last_page else None,
    }


def idb_theme_resource_sort_options() -> list[dict[str, str]]:
    """Return the sort options of the dataset resources HTMX panel.

    The custom order (the one set with "Reorder resources") comes first and is
    the default. The rest reuse the Explore Highlights / Datasets labels and
    option names, applied to resources of the current dataset.
    """
    return [
        {"value": RESOURCE_CUSTOM_SORT, "label": _("Custom order")},
        *idb_theme_highlights_sort_options(),
    ]


def idb_theme_activity_type_options() -> list[dict[str, str]]:
    """Return activity-type filter options for the change-history panel."""
    try:
        from ckanext.activity.logic.validators import VALIDATORS_PACKAGE_ACTIVITY_TYPES  # noqa: PLC0415
    except ImportError:
        return []

    return [
        {"value": activity_type, "label": activity_type.replace("_", " ").title()}
        for activity_type in VALIDATORS_PACKAGE_ACTIVITY_TYPES
    ]


def idb_theme_user_initials(user_ref: str | None) -> str:
    """Return up to two initials for a user avatar.

    Prefers ``fullname`` (first letter of the first and last words). Falls back
    to the first two characters of ``name`` when fullname is empty.
    """
    if not user_ref:
        return "?"

    user = model.User.get(user_ref)
    if not user:
        return str(user_ref)[:2].upper() or "?"

    fullname = (user.fullname or "").strip()
    if fullname:
        words = [word for word in re.split(r"[\s,]+", fullname) if word]
        if len(words) == 1:
            return words[0][:2].upper()
        return f"{words[0][0]}{words[-1][0]}".upper()

    name = (user.name or "").strip()
    if name:
        return name[:2].upper()
    return "?"


def idb_theme_activity_item_html(
    item_html: str | Markup,
    initials: str,
    *,
    hide_changes: bool = False,
) -> Markup:
    """Swap the CKAN fa-stack icon for a blue initials avatar.

    Leaves the avatar as its own sibling and wraps the remaining ``<li>``
    content in ``.change-history-body`` so the row can use flex centering
    instead of absolute positioning. Strips core ``|`` pipe separators inside
    ``.date`` so timestamp and detail links lay out with flex spacing. When
    ``hide_changes`` is true, omits the ``Changes`` link for activities that
    have no earlier package snapshot to diff against.

    Works on a plain string so Markup-aware ``replace`` cannot escape the
    injected HTML (that was breaking the change-history list).
    """
    avatar = (
        f'<span class="change-history-avatar" aria-hidden="true">'
        f"{escape(initials)}</span>"
    )
    text = re.sub(
        r'<span class="fa-stack fa-lg">.*?</span>\s*',
        lambda _: avatar,
        str(item_html),
        count=1,
        flags=re.DOTALL,
    )

    def _clean_date(match: re.Match[str]) -> str:
        open_tag, body, close_tag = match.groups()
        if hide_changes:
            body = re.sub(
                r'(?:&nbsp;|\s)*\|?(?:&nbsp;|\s)*<a\b[^>]*href="[^"]*/changes/[^"]*"[^>]*>.*?</a>',
                "",
                body,
                flags=re.DOTALL,
            )
        body = re.sub(r"(?:&nbsp;|\s)*\|(?:&nbsp;|\s)*(?=<a\b)", "\n", body)
        return f"{open_tag}{body}{close_tag}"

    text = re.sub(
        r'(<span class="date"[^>]*>)(.*?)(</span>)',
        _clean_date,
        text,
        count=1,
        flags=re.DOTALL,
    )
    text = re.sub(
        r'(<span class="change-history-avatar"[^>]*>.*?</span>)(.*?)(</li>\s*)$',
        r'\1<span class="change-history-body">\2</span>\3',
        text,
        count=1,
        flags=re.DOTALL,
    )
    return Markup(text)  # noqa: S704 - CKAN's rendered activity item plus an escaped avatar


def idb_theme_activity_earliest_package_timestamp(package_id: str | None) -> datetime.datetime | None:
    """Return the earliest timestamp of a package-snapshot activity for ``package_id``."""
    if not package_id or not p.plugin_loaded("activity"):
        return None
    try:
        from ckanext.activity.model.activity import Activity  # noqa: PLC0415
    except ImportError:
        return None

    stmt = (
        sa.select(Activity.timestamp, Activity.data)
        .where(
            Activity.object_id == package_id,
            Activity.activity_type.in_(PACKAGE_SNAPSHOT_ACTIVITY_TYPES),
        )
        .order_by(Activity.timestamp.asc())
    )
    for timestamp, data in model.Session.execute(stmt):
        if isinstance(data, dict) and "package" in data:
            return timestamp
    return None


def idb_theme_activity_has_previous_package(
    activity: dict[str, Any],
    earliest_timestamp: datetime.datetime | None,
) -> bool:
    """Return True when an earlier package-snapshot activity exists to diff against."""
    if earliest_timestamp is None:
        return False

    timestamp = activity.get("timestamp")
    if not timestamp:
        return False

    if isinstance(timestamp, str):
        try:
            timestamp = datetime.datetime.fromisoformat(timestamp)
        except ValueError:
            return False

    return bool(timestamp > earliest_timestamp)


def idb_theme_package_activity(
    pkg: dict[str, Any],
    activity_type: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Return a filtered, offset/limit page of package activities for the offcanvas panel.

    Unknown limit values fall back to the default (9). ``offset`` is snapped
    down to the start of the last page when it would land past the end.
    """
    activity_type, limit, offset = _activity_page_args(activity_type, limit, offset)

    pkg_id = pkg.get("id") or ""
    pkg_name = pkg.get("name") or pkg_id
    activities: list[dict[str, Any]] = []
    item_count = 0

    if pkg_id and p.plugin_loaded("activity"):
        try:
            count = _package_activity_count(pkg_id, activity_type or None)
            page_offset = ((count - 1) // limit) * limit if count and offset >= count else offset
            activities = _package_activity_list(pkg_id, activity_type, limit, page_offset)
            item_count, offset = count, page_offset
        except (tk.ObjectNotFound, tk.NotAuthorized, tk.ValidationError):
            pass

    last_offset = ((item_count - 1) // limit) * limit if item_count else 0

    def page_url(next_offset: int) -> str:
        params: dict[str, Any] = {
            "id": pkg_name,
            "limit": limit,
            "offset": next_offset,
        }
        if activity_type:
            params["activity_type"] = activity_type
        return tk.h.url_for("idb_theme.package_activity", **params)

    return {
        "activity_type": activity_type,
        "activity_type_param": ACTIVITY_TYPE_PARAM,
        "limit": limit,
        "limit_param": ACTIVITY_LIMIT_PARAM,
        "limit_options": ACTIVITY_LIMIT_OPTIONS,
        "offset": offset,
        "offset_param": ACTIVITY_OFFSET_PARAM,
        "item_count": item_count,
        "activities": activities,
        "first_item": min(offset + 1, item_count) if item_count else 0,
        "last_item": min(offset + limit, item_count),
        "endpoint": tk.h.url_for("idb_theme.package_activity", id=pkg_name),
        "first_url": page_url(0) if offset > 0 else None,
        "previous_url": page_url(max(offset - limit, 0)) if offset > 0 else None,
        "next_url": page_url(offset + limit) if offset + limit < item_count else None,
        "last_url": page_url(last_offset) if offset < last_offset else None,
    }


def idb_theme_package_resources(
    pkg: dict[str, Any],
    sort: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """Return a filtered, sorted, offset/limit page of resources for the dataset read panel.

    Unknown sort/limit values fall back to the defaults. ``offset`` is snapped
    down to the start of the last page when it would land past the end.
    """
    sort, limit, offset, q = _resource_page_args(sort, limit, offset, q)

    resources = _attach_resource_download_counts(
        _filter_package_resources(pkg.get("resources") or [], q),
        pkg.get("id"),
    )
    resources = _sorted_package_resources(resources, sort)
    item_count = len(resources)
    if item_count and offset >= item_count:
        offset = ((item_count - 1) // limit) * limit

    page_resources = resources[offset : offset + limit]
    last_offset = ((item_count - 1) // limit) * limit if item_count else 0
    pkg_id = pkg.get("name") or pkg.get("id")

    def page_url(next_offset: int) -> str:
        params: dict[str, Any] = {
            "id": pkg_id,
            "sort": sort,
            "limit": limit,
            "offset": next_offset,
        }
        if q:
            params["q"] = q
        return tk.h.url_for("idb_theme.package_resources", **params)

    return {
        "sort": sort,
        "sort_param": RESOURCE_SORT_PARAM,
        "limit": limit,
        "limit_param": RESOURCE_LIMIT_PARAM,
        "limit_options": RESOURCE_LIMIT_OPTIONS,
        "offset": offset,
        "offset_param": RESOURCE_OFFSET_PARAM,
        "q": q,
        "q_param": RESOURCE_Q_PARAM,
        "item_count": item_count,
        "resources": page_resources,
        "first_item": min(offset + 1, item_count) if item_count else 0,
        "last_item": min(offset + limit, item_count),
        "endpoint": tk.h.url_for("idb_theme.package_resources", id=pkg_id),
        "first_url": page_url(0) if offset > 0 else None,
        "previous_url": page_url(max(offset - limit, 0)) if offset > 0 else None,
        "next_url": page_url(offset + limit) if offset + limit < item_count else None,
        "last_url": page_url(last_offset) if offset < last_offset else None,
    }


def idb_theme_resource_card(
    pkg: dict[str, Any],
    resource: dict[str, Any],
    *,
    is_activity_archive: bool = False,
) -> dict[str, Any]:
    """Collect the values displayed on a dataset resource card."""
    title = tk.h.get_translated(resource, "name") or resource.get("name") or resource.get("id")
    description = tk.h.get_translated(resource, "description") or resource.get("description") or ""
    fmt = (resource.get("format") or "").strip()
    start, end = _year(resource.get("temporal_start")), _year(resource.get("temporal_end"))
    coverage = [year for year in dict.fromkeys([start, end]) if year]
    size_bytes = resource.get("byteSize") if resource.get("byteSize") not in (None, "") else resource.get("size")
    size_label = None
    try:
        if size_bytes not in (None, ""):
            size_label = tk.h.localised_filesize(int(size_bytes))
    except (TypeError, ValueError):
        size_label = None

    preview_url = tk.h.url_for(
        f"{pkg['type']}_resource.read",
        id=pkg["name"],
        resource_id=resource["id"],
    )
    download_url = _resource_download_url(pkg, resource, is_activity_archive=is_activity_archive)
    # files of this site are downloaded in place; only links to other sites need a new tab
    download_external = bool(download_url) and (resource.get("url_type") or "") not in _DOWNLOAD_URL_TYPES
    downloads = resource.get("num_downloads")
    if downloads is None:
        stamped = _attach_resource_download_counts([resource], pkg.get("id"))
        downloads = stamped[0].get("num_downloads") if stamped else 0

    return {
        "title": title,
        "description": description,
        "format": fmt.upper() if fmt else None,
        "coverage": coverage,
        "coverage_label": (
            _("{period} (Coverage)").format(period=" - ".join(coverage)) if coverage else None
        ),
        "downloads": downloads or 0,
        "size": size_label,
        "preview_url": preview_url,
        "download_url": download_url,
        "download_external": download_external,
        "format_tip": _resource_format_tip(fmt),
        "created": resource.get("created"),
        "last_modified": resource.get("last_modified") or resource.get("metadata_modified"),
        "id": resource.get("id"),
    }


def idb_theme_sibling_resources(pkg: dict[str, Any], current_resource_id: str | None = None) -> dict[str, Any]:
    """Return other resources of the dataset for the resource-page sidebar.

    Excludes ``current_resource_id``. ``total`` is the full resource count of
    the dataset (including the current one).
    """
    resources = pkg.get("resources") or []
    stamped = _attach_resource_download_counts(resources, pkg.get("id"))
    siblings = [
        idb_theme_resource_card(pkg, resource)
        for resource in stamped
        if resource.get("id") != current_resource_id
    ]
    return {
        "total": len(resources),
        "resources": siblings,
    }


def idb_theme_can_read_resource(resource: Any, *, is_activity_archive: bool = False) -> bool:
    """Return whether the current user can open or download a resource.

    Checks ``resource_show`` when the resource exists in the database so current
    embargoes and role restrictions apply to live and archived views alike.
    When an archived resource has been purged from the database, fall back to
    sysadmin access or a non-empty (unredacted) URL.
    """
    if not has_request_context():
        return True

    is_archive = bool(is_activity_archive) or (
        tk.request.endpoint in ("activity.resource_history", "iadb_iar.resource_history")
    )
    resource_id = resource.get("id") if isinstance(resource, dict) else getattr(resource, "id", None)
    if not resource_id:
        return not is_archive

    if model.Resource.get(resource_id) is not None:
        return idb_theme_check_access("resource_show", {"id": resource_id})

    if not is_archive:
        return True

    url = resource.get("url") if isinstance(resource, dict) else getattr(resource, "url", None)
    return idb_theme_check_access("sysadmin") or (bool(url.strip()) if isinstance(url, str) else False)


# Resource URL types with a Download link of this site; the rest point to other sites
_DOWNLOAD_URL_TYPES = frozenset({"upload", "tabledesigner", "tabledesigner-ro"})


def _resource_download_url(
    pkg: dict[str, Any],
    resource: dict[str, Any],
    *,
    is_activity_archive: bool = False,
) -> str | None:
    """Return the download or external URL for a resource."""
    resource_id = resource.get("id")
    if not resource_id or not idb_theme_can_read_resource(resource, is_activity_archive=is_activity_archive):
        return None

    raw_url = resource.get("url")
    url = raw_url.strip() if isinstance(raw_url, str) else ""

    if resource.get("url_type") == "tabledesigner":
        # a dynamic table has no file: its data is the DataStore, which serves the dump
        if resource.get("datastore_active") and tk.h.plugin_loaded("datastore"):
            return tk.h.url_for("datastore.dump", resource_id=resource_id)
        return None

    if resource.get("url_type") == "upload":
        if not url:
            return None
        filename = url.rsplit("/", 1)[-1] or None
        return tk.h.url_for(
            f"{pkg['type']}_resource.download",
            id=pkg["name"],
            resource_id=resource_id,
            filename=filename,
        )

    return url if url and tk.h.is_url(url) else None


def _resource_format_tip(fmt: str) -> str | None:
    """Hint text shown under a resource card for known formats."""
    key = (fmt or "").strip().upper()
    tips = {
        # Data files
        "CSV": _(
            "CSV file. Opens in Excel, Google Sheets, R, Python (pandas) or any statistical software."
        ),
        "XLSX": _("Excel file. Opens in Excel, Google Sheets or LibreOffice."),
        "XLS": _("Excel file. Opens in Excel, Google Sheets or LibreOffice."),
        "XLSM": _("Excel file with macros. Opens in Excel. Macros may need to be enabled."),
        "DTA": _("Stata file. Opens in Stata, R (haven) or Python (pandas)."),
        "SAV": _("SPSS file. Opens in SPSS, R (haven) or Python (pandas)."),
        "JSON": _("JSON file. For developers. Opens in a text editor or any programming language."),
        "XML": _("XML file. For developers. Opens in a text editor or any programming language."),
        # Code files
        "DO": _("Stata script. Opens in Stata or any text editor."),
        "R": _("R script. Opens in R, RStudio or any text editor."),
        "PY": _("Python script. Opens in Python or any text editor."),
        # Documents
        "PDF": _("PDF document. Opens in any PDF reader or web browser."),
        "DOCX": _("Word document. Opens in Word, Google Docs or LibreOffice."),
        "DOC": _("Word document. Opens in Word, Google Docs or LibreOffice."),
        "PPT": _("PowerPoint presentation. Opens in PowerPoint, Google Slides or LibreOffice."),
        "PPTX": _("PowerPoint presentation. Opens in PowerPoint, Google Slides or LibreOffice."),
        "HTML": _("Web page. Opens in any web browser."),
        # Images
        "PNG": _("Image file. Opens in any image viewer or web browser."),
        "JPEG": _("Image file. Opens in any image viewer or web browser."),
        "JPG": _("Image file. Opens in any image viewer or web browser."),
        "GIF": _("Image file. Opens in any image viewer or web browser."),
        "BMP": _("Image file. Opens in any image viewer or web browser."),
        # Archives
        "ZIP": _("ZIP archive. Unzip it to see the files inside."),
        "RAR": _("RAR archive. Unzip it with a tool such as 7-Zip or WinRAR."),
        "GZ": _("Compressed file. Unzip it with a tool such as 7-Zip."),
        # Links
        "LINK": _("Link to an external website. Opens in a new tab."),
    }
    return tips.get(key)


def _activity_page_args(activity_type: str | None, limit: int | None, offset: int | None) -> tuple[str, int, int]:
    """Return the activity filter and page: the arguments, else the request's, with defaults for unknown values."""
    if has_request_context():
        args = tk.request.args
        activity_type = args.get(ACTIVITY_TYPE_PARAM) if activity_type is None else activity_type
        limit = args.get(ACTIVITY_LIMIT_PARAM, type=int) if limit is None else limit
        offset = args.get(ACTIVITY_OFFSET_PARAM, type=int) if offset is None else offset

    type_values = {option["value"] for option in idb_theme_activity_type_options()}
    return (
        activity_type if activity_type in type_values else "",
        limit if limit in ACTIVITY_LIMIT_OPTIONS else DEFAULT_ACTIVITY_LIMIT,
        max(offset or 0, 0),
    )


def _package_activity_list(package_id: str, activity_type: str, limit: int, offset: int) -> list[dict[str, Any]]:
    """Return one page of the package's activities, as the current user sees them."""
    context: Context = {"user": tk.current_user.name, "auth_user_obj": tk.current_user}
    data_dict: dict[str, Any] = {"id": package_id, "limit": limit, "offset": offset}
    if activity_type:
        data_dict["activity_types"] = [activity_type]
    return tk.get_action("package_activity_list")(context, data_dict)


def _resource_page_args(
    sort: str | None, limit: int | None, offset: int | None, q: str | None
) -> tuple[str, int, int, str]:
    """Return the resources sort, page and query: the arguments, else the request's; defaults for unknown values."""
    if has_request_context():
        args = tk.request.args
        sort = args.get(RESOURCE_SORT_PARAM) if sort is None else sort
        limit = args.get(RESOURCE_LIMIT_PARAM, type=int) if limit is None else limit
        offset = args.get(RESOURCE_OFFSET_PARAM, type=int) if offset is None else offset
        q = args.get(RESOURCE_Q_PARAM) if q is None else q

    sort_values = {option["value"] for option in idb_theme_resource_sort_options()}
    return (
        sort if sort in sort_values else DEFAULT_RESOURCE_SORT,
        limit if limit in RESOURCE_LIMIT_OPTIONS else DEFAULT_RESOURCE_LIMIT,
        max(offset or 0, 0),
        (q or "").strip(),
    )


def _filter_package_resources(resources: list[dict[str, Any]], q: str) -> list[dict[str, Any]]:
    """Filter resources by a free-text query against name, description and format."""
    if not q:
        return list(resources)

    needle = q.lower()
    matched = []
    for resource in resources:
        name = (tk.h.get_translated(resource, "name") or resource.get("name") or "").lower()
        description = (
            tk.h.get_translated(resource, "description") or resource.get("description") or ""
        ).lower()
        fmt = (resource.get("format") or "").lower()
        if needle in name or needle in description or needle in fmt:
            matched.append(resource)
    return matched


def _is_visible_resource_view_data(data: Any, readable: dict[str | None, bool]) -> bool:
    """Return True when the resource referenced by a resource-view activity is readable."""
    resource_id = data.get("resource_id") if isinstance(data, dict) else None
    if resource_id not in readable:
        readable[resource_id] = bool(resource_id) and idb_theme_can_read_resource(
            {"id": resource_id}, is_activity_archive=True
        )
    return readable[resource_id]


def _package_activity_count(package_id: str, activity_type: str | None = None) -> int:
    """Return the number of visible activities about a package."""
    try:
        from ckanext.activity.logic.action import _get_user_permission_labels  # noqa: PLC0415
        from ckanext.activity.model.activity import (  # noqa: PLC0415
            Activity,
            _filter_activities_by_permission_labels,
            _filter_activitites_from_type,
            _filter_activitites_from_users,
            _package_activity_query,
        )
    except ImportError:
        return 0

    context: Context = {"user": tk.current_user.name, "auth_user_obj": tk.current_user}
    query = _filter_activitites_from_users(_package_activity_query(package_id))
    if activity_type:
        query = _filter_activitites_from_type(query, include=True, types=[activity_type])
    query = _filter_activities_by_permission_labels(query, _get_user_permission_labels(context))

    if activity_type and activity_type not in RESOURCE_VIEW_ACTIVITY_TYPES:
        return int(query.count())

    non_view_count = int(query.filter(~Activity.activity_type.in_(RESOURCE_VIEW_ACTIVITY_TYPES)).count())
    readable: dict[str | None, bool] = {}
    view_rows = query.with_entities(Activity.data).filter(Activity.activity_type.in_(RESOURCE_VIEW_ACTIVITY_TYPES))
    visible_view_count = sum(1 for (data,) in view_rows if _is_visible_resource_view_data(data, readable))
    return non_view_count + visible_view_count


def _attach_resource_download_counts(
    resources: list[dict[str, Any]], package_id: str | None
) -> list[dict[str, Any]]:
    """Stamp ``num_downloads`` on resources for the panel (one query per render).

    Loaded only here — not on every ``package_show`` — via tracking's
    package-scoped aggregate. Missing tracking / package id leaves counts at 0.
    """
    downloads: dict[str, int] = {}
    if package_id and p.plugin_loaded("iadb_iar_tracking"):
        try:
            from ckanext.iadb_iar_tracking.tracking import EventReader  # noqa: PLC0415
        except ImportError:
            pass
        else:
            downloads = EventReader().get_downloads_for_package_resources(package_id)

    return [
        {**resource, "num_downloads": downloads.get(resource["id"], 0)}
        if resource.get("id")
        else resource
        for resource in resources
    ]


def _sorted_package_resources(resources: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    """Return a new list of resources sorted by the chosen option.

    ``order`` (custom, the saved resource ``position``) is the default. The rest
    match ``idb_theme_highlights_sort_options``: ``data`` (temporal coverage),
    ``downloads``, ``created``, ``modified``.
    """
    items = list(resources)

    def modified_key(resource: dict[str, Any]) -> str:
        return resource.get("last_modified") or resource.get("metadata_modified") or resource.get("created") or ""

    if sort == RESOURCE_CUSTOM_SORT:
        items.sort(
            key=lambda resource: (
                resource.get("position") is None,
                resource.get("position") if resource.get("position") is not None else 0,
            )
        )
    elif sort == "data":
        items.sort(
            key=lambda resource: (
                _year(resource.get("temporal_end")) or "",
                _year(resource.get("temporal_start")) or "",
                modified_key(resource),
            ),
            reverse=True,
        )
    elif sort == "downloads":
        items.sort(
            key=lambda resource: (
                resource.get("num_downloads") or 0,
                modified_key(resource),
            ),
            reverse=True,
        )
    elif sort == "created":
        items.sort(key=lambda resource: resource.get("created") or "", reverse=True)
    else:
        # ``modified`` (default): recently added or updated resources.
        items.sort(key=modified_key, reverse=True)

    return items


def idb_theme_data_projects(limit: int = 4) -> dict[str, Any]:
    """Get the most downloaded Data Projects for the homepage.

    Only projects with a cover image are shown. Projects that contain
    institutional datasets are preferred; when there are not enough of them,
    other projects with a cover image fill the free places. The chosen
    projects are sorted by downloads, highest first.
    """
    group_type = tk.h.default_group_type("group")
    stats = _group_stats()

    def downloads(name: str) -> int:
        return stats.get(name, {}).get("downloads", 0)

    names = [
        name
        for (name,) in model.Session.query(model.Group.name)
        .filter(model.Group.type == group_type)
        .filter(model.Group.state == "active")
        .filter(model.Group.is_organization == False)  # noqa: E712
        .filter(model.Group.image_url.isnot(None))
        .filter(model.Group.image_url != "")
    ]
    names.sort(key=downloads, reverse=True)

    chosen = [name for name in names if stats.get(name, {}).get("institutional")][:limit]
    chosen += [name for name in names if name not in chosen][: limit - len(chosen)]
    chosen.sort(key=downloads, reverse=True)

    projects = []
    for name in chosen:
        try:
            group = tk.get_action("group_show")(
                {},
                {
                    "id": name,
                    "include_datasets": False,
                    "include_dataset_count": False,
                    "include_extras": False,
                    "include_users": False,
                    "include_groups": False,
                    "include_tags": False,
                    "include_followers": False,
                },
            )
        except (tk.ObjectNotFound, tk.NotAuthorized):
            continue

        projects.append(
            {
                "title": group["display_name"],
                "description": group.get("description") or "",
                "image": group.get("image_display_url"),
                "datasets": stats.get(name, {}).get("datasets", 0),
                "url": tk.h.url_for(f"{group_type}.read", id=group["name"]),
            }
        )

    return {
        "total": idb_theme_get_group_count(),
        "projects": projects,
        "url": tk.h.url_for(f"{group_type}.index"),
    }


def _group_stats() -> dict[str, dict[str, int]]:
    """Count the datasets, institutional datasets and downloads of every group.

    Only datasets the current user can see are counted.
    """
    stats: dict[str, dict[str, int]] = {}
    institutional_values = _institutional_governance_values(tk.h.default_package_type())
    rows = tk.config.get("ckan.search.rows_max")
    start = 0

    while True:
        result = tk.get_action("package_search")(
            {"user": tk.current_user.name},
            {
                "fq": "groups:[* TO *]",
                "fl": ["id", "groups", INFO_GRAPH_GOV_CATEGORY_FACET],
                "rows": rows,
                "start": start,
                "include_private": tk.config.get("ckan.search.default_include_private"),
            },
        )

        for pkg in result["results"]:
            institutional = any(
                value in institutional_values for value in pkg.get(INFO_GRAPH_GOV_CATEGORY_FACET) or []
            )
            for name in pkg.get("groups") or []:
                group = stats.setdefault(name, {"datasets": 0, "institutional": 0, "downloads": 0})
                group["datasets"] += 1
                group["institutional"] += institutional
                group["downloads"] += idb_theme_download_count(pkg)

        start += rows
        if start >= result["count"]:
            return stats


def idb_theme_explore_themes(limit: int = 8) -> dict[str, Any]:
    """Get the themes with the most datasets for the homepage.

    Only datasets the current user can see are counted.
    """
    dataset_type = tk.h.default_package_type()
    lang = tk.h.lang()

    result = tk.get_action("package_search")(
        {"user": tk.current_user.name},
        {
            "rows": 0,
            "facet.field": [HOME_THEME_FACET],
            "facet.limit": -1,
            "include_private": tk.config.get("ckan.search.default_include_private"),
        },
    )
    items = result.get("search_facets", {}).get(HOME_THEME_FACET, {}).get("items", [])
    items = sorted(items, key=lambda item: (-item["count"], item["name"]))

    # the facet holds English labels: find the vocabulary choices by them, to
    # show the label in the current language and the icon named by the choice ID
    choices = {
        tk.h.scheming_language_text(choice.get("label", choice["value"]), "en"): choice
        for choice in _field_choices(dataset_type, "theme")
    }
    items = [item for item in items if item["name"] in choices]

    return {
        "total": len(items),
        "themes": [
            {
                "id": choices[item["name"]]["value"],
                "name": tk.h.scheming_language_text(choices[item["name"]].get("label", item["name"]), lang),
                "count": item["count"],
                "url": tk.h.url_for(f"{dataset_type}.search", **{HOME_THEME_FACET: item["name"]}),
            }
            for item in items[:limit]
        ],
        # a portal with a page of all themes links it by chaining the helper
        "url": tk.h.url_for(f"{dataset_type}.search"),
    }


def idb_theme_main_nav() -> list[dict[str, Any]]:
    """Get the items of the main menu.

    name   - the item ID, for plugins that add items next to it.
    label  - the item text.
    url    - the page URL.
    active - whether the current page belongs to the item.

    Portal plugins add their pages by chaining the helper.
    """
    dataset_type = tk.h.default_package_type()
    group_type = tk.h.default_group_type("group")
    org_type = tk.h.default_group_type("organization")
    endpoint = (tk.request.endpoint or "") if has_request_context() else ""

    return [
        {
            "name": "datasets",
            "label": tk.h.humanize_entity_type("package", dataset_type, "main nav") or _("Datasets"),
            "url": tk.h.url_for(f"{dataset_type}.search"),
            "active": endpoint.startswith((dataset_type, f"{dataset_type}_resource")),
        },
        {
            "name": "groups",
            "label": tk.h.humanize_entity_type("group", group_type, "main nav") or _("Groups"),
            "url": tk.h.url_for(f"{group_type}.index"),
            "active": endpoint.startswith(group_type),
        },
        {
            "name": "organizations",
            "label": tk.h.humanize_entity_type("organization", org_type, "main nav") or _("Organizations"),
            "url": tk.h.url_for(f"{org_type}.index"),
            "active": endpoint.startswith(org_type),
        },
        {
            "name": "about",
            "label": _("About"),
            "url": tk.h.url_for("home.about"),
            "active": endpoint == "home.about",
        },
    ]


def idb_theme_explore_countries() -> dict[str, Any]:
    """Get the number of countries covered by the datasets the user can see."""
    dataset_type = tk.h.default_package_type()

    result = tk.get_action("package_search")(
        {"user": tk.current_user.name},
        {
            "rows": 0,
            "facet.field": [INFO_GRAPH_COUNTRY_FACET],
            "facet.limit": -1,
            "include_private": tk.config.get("ckan.search.default_include_private"),
        },
    )

    return {
        "total": len(result.get("search_facets", {}).get(INFO_GRAPH_COUNTRY_FACET, {}).get("items", [])),
        # a portal with a page of all countries links it by chaining the helper
        "url": tk.h.url_for(f"{dataset_type}.search"),
    }


def idb_theme_advanced_search_config() -> dict[str, Any]:
    """Get the field definitions of the advanced search form.

    The keys are the Solr fields searched by the composite search plugin. The
    options of the dropdowns are the facet values of the datasets the current
    user can see, so every option matches at least one dataset.
    """
    select_fields = [
        ADVANCED_SEARCH_ORGANIZATION_FIELD,
        ADVANCED_SEARCH_FORMAT_FIELD,
        ADVANCED_SEARCH_LICENSE_FIELD,
    ]
    result = tk.get_action("package_search")(
        {"user": tk.current_user.name},
        {
            "rows": 0,
            "facet.field": select_fields,
            "facet.limit": -1,
            "include_private": tk.config.get("ckan.search.default_include_private"),
        },
    )
    facets = result.get("search_facets", {})

    def options(field: str) -> list[dict[str, str]]:
        items = facets.get(field, {}).get("items", [])
        return [
            {"value": item["name"], "label": item["display_name"]}
            for item in sorted(items, key=lambda item: item["display_name"].lower())
        ]

    term_placeholder = _("Enter a search term")
    definitions = {
        "text": {
            "type": "text",
            "label": _("Any attribute"),
            "placeholder": term_placeholder,
            "default": True,
        },
        "title": {
            "type": "text",
            "label": _("Dataset title"),
            "placeholder": term_placeholder,
        },
        "notes": {
            "type": "text",
            "label": _("Description"),
            "placeholder": term_placeholder,
        },
        ADVANCED_SEARCH_ORGANIZATION_FIELD: {
            "type": "select",
            "label": _("Organizational Unit"),
            "placeholder": _("Select an organizational unit"),
            "options": options(ADVANCED_SEARCH_ORGANIZATION_FIELD),
        },
        ADVANCED_SEARCH_FORMAT_FIELD: {
            "type": "select",
            "label": _("Format"),
            "placeholder": _("Select a format"),
            "options": options(ADVANCED_SEARCH_FORMAT_FIELD),
        },
        ADVANCED_SEARCH_LICENSE_FIELD: {
            "type": "select",
            "label": _("Licenses"),
            "placeholder": _("Select a license"),
            "options": options(ADVANCED_SEARCH_LICENSE_FIELD),
        },
        ADVANCED_SEARCH_TAGS_FIELD: {
            "type": "text",
            "label": _("Tags"),
            "placeholder": term_placeholder,
        },
    }

    # the text of the attached documents, extracted by ckanext-resource-indexer
    attachments_field = tk.config.get(ADVANCED_SEARCH_ATTACHMENTS_FIELD_OPTION)
    if attachments_field and p.plugin_loaded("resource_indexer"):
        definitions[attachments_field] = {
            "type": "text",
            "label": _("Document attachments"),
            "placeholder": term_placeholder,
        }

    return {
        "definitions": definitions,
        "order": list(definitions),
    }


def idb_theme_dataset_card(pkg: dict[str, Any], variant: str = "full") -> dict[str, Any]:
    """Collect the values displayed on the dataset card; a "search" card marks the search words.

    `title` is the whole title; `shown_title` and `shown_notes` are cut to the card lengths.
    """
    lang = tk.h.lang()

    gov_labels = _vocab_labels(pkg, "gov_category", lang)
    tags = _fluent_values(pkg, "tags_translated", lang) or [t["display_name"] for t in pkg.get("tags", [])]

    start, end = _year(pkg.get("temporal_start")), _year(pkg.get("temporal_end"))
    title = tk.h.get_translated(pkg, "title") or pkg.get("title") or pkg.get("name", "")
    notes = tk.h.get_translated(pkg, "notes") or pkg.get("notes")

    marks = _search_marks(pkg, title, notes) if variant == "search" else {}
    return {
        "title": title,
        "shown_title": marks.get("title") or _fit(title, CARD_TITLE_LENGTH, CARD_TITLE_LEEWAY),
        "shown_notes": marks.get("notes") or tk.h.markdown_extract(notes, extract_length=CARD_DESCRIPTION_LENGTH),
        "resources": marks.get("resources", []),
        "more_resources": marks.get("more_resources", 0),
        "themes": _vocab_labels(pkg, "theme", lang),
        "units": _vocab_labels(pkg, "unitResponsible", lang),
        "countries": _vocab_labels(pkg, "spatial_coverage", lang),
        "coverage": [year for year in dict.fromkeys([start, end]) if year],
        "governance": gov_labels[0] if gov_labels else None,
        "tags": tags,
        "formats": tk.h.dict_list_reduce(pkg.get("resources", []), "format"),
        "published": _date(pkg.get("metadata_created")),
        "modified": _date(pkg.get("metadata_modified")),
        "downloads": idb_theme_download_count(pkg),
    }


def idb_theme_highlight_field(field: str, lang: str) -> str:
    """The index field of a text in one language, e.g. `title_i18n_es`, by which the search highlight is keyed."""
    return f"{field}_i18n_{lang}"


def idb_theme_bold(text: str) -> Markup:
    """Escape a text and show its marked search words in bold."""
    bold = re.sub(f"{HIGHLIGHT_START}(.*?){HIGHLIGHT_END}", r"<strong>\1</strong>", str(escape(text)), flags=re.DOTALL)
    return Markup(_unmarked(bold))  # noqa: S704 - the text is escaped before the tags are added


def _search_marks(pkg: dict[str, Any], title: str, notes: str | None) -> dict[str, Any]:
    """The marked title and description, cut to the card lengths, and the matching resources of a result.

    Without the search highlight (`HIGHLIGHT_KEY`), the typed words are marked.
    """
    highlight = pkg.get(HIGHLIGHT_KEY)
    if highlight is None:
        query = tk.request.args.get("q", "") if has_request_context() else ""
        words = [word for word in re.findall(r"\w+", query) if len(word) > 1 and word not in SEARCH_OPERATORS]
        if not words:
            return {}
        return {
            "title": _marked_title(_mark_words(title, words)),
            "notes": _marked_description(_mark_words(notes, words)),
        }

    marks = {field: {_unmarked(text): text for text in texts} for field, texts in highlight.items()}
    resources = [resource for resource in pkg.get("resources") or [] if _resource_matches(resource, marks)]
    title_marks = highlight.get(idb_theme_highlight_field("title", _shown_language(pkg, "title"))) or [None]
    notes_marks = highlight.get(idb_theme_highlight_field("notes", _shown_language(pkg, "notes"))) or [None]
    return {
        "title": _marked_title(title_marks[0]),
        "notes": _marked_description(notes_marks[0]),
        "resources": [_resource_line(pkg, resource, marks) for resource in resources[:SEARCH_CARD_RESOURCES]],
        "more_resources": max(len(resources) - SEARCH_CARD_RESOURCES, 0),
    }


def _marked_title(text: str | None) -> str | None:
    return _fit(text, CARD_TITLE_LENGTH, CARD_TITLE_LEEWAY) if text else None


def _marked_description(text: str | None) -> str | None:
    """The marked description as plain text, cut to the card length.

    When the cut would hide the first mark, the text starts a few words before it.
    """
    if not text:
        return None
    plain = " ".join(tk.h.markdown_extract(text, extract_length=0).split())
    shown = _fit(plain, CARD_DESCRIPTION_LENGTH)
    start = plain.find(HIGHLIGHT_START)
    if start < 0 or HIGHLIGHT_START in shown:
        return shown
    cut = plain.find(" ", start - CARD_DESCRIPTION_LEAD, start)
    return _fit(ELLIPSIS + plain[cut + 1 if cut >= 0 else start - CARD_DESCRIPTION_LEAD :], CARD_DESCRIPTION_LENGTH)


def _fit(text: str, length: int, leeway: int = 0) -> str:
    """Cut a text, marked or not, as the `truncate` template filter does, counting only visible characters.

    A text up to `leeway` characters longer stays whole. A cut drops the last
    word it splits, unless the text has no space to cut at, and closes a cut mark.
    """
    if len(_unmarked(text)) <= length + leeway:
        return text
    kept, visible = "", 0
    for char in text:
        if char not in (HIGHLIGHT_START, HIGHLIGHT_END):
            if visible == length - len(ELLIPSIS):
                break
            visible += 1
        kept += char
    kept = kept.rsplit(" ", 1)[0]
    if kept.count(HIGHLIGHT_START) > kept.count(HIGHLIGHT_END):
        kept += HIGHLIGHT_END
    return kept + ELLIPSIS


def _resource_matches(resource: dict[str, Any], marks: dict[str, dict[str, str]]) -> bool:
    """Whether the search marked the name or the description of a resource, in any language."""
    return any(
        str(value or "").strip() in marks.get(idb_theme_highlight_field(f"res_{field}", lang), {})
        for field in ("name", "description")
        for lang, value in (resource.get(f"{field}_translated") or {}).items()
    )


def _resource_line(pkg: dict[str, Any], resource: dict[str, Any], marks: dict[str, dict[str, str]]) -> dict[str, Any]:
    """The marked name, the format and the page of a matching resource; no page when its URL is hidden."""
    name = tk.h.get_translated(resource, "name") or resource.get("name") or tk.h.resource_display_name(resource)
    field = idb_theme_highlight_field("res_name", _shown_language(resource, "name"))
    page = f"{pkg['type']}_resource.read"
    return {
        "name": marks.get(field, {}).get(name.strip(), name),
        "format": (resource.get("format") or "").lstrip("."),
        "page_url": tk.h.url_for(page, id=pkg["name"], resource_id=resource["id"]) if resource.get("url") else None,
    }


def _shown_language(item: dict[str, Any], field: str) -> str:
    """The language of the text `h.get_translated` shows: the page language, else the default one."""
    lang = tk.h.lang()
    return lang if (item.get(f"{field}_translated") or {}).get(lang) else tk.config.get("ckan.locale_default")


def _mark_words(text: str | None, words: list[str]) -> str | None:
    """Mark the given words in a text, ignoring case."""
    if not text:
        return None
    pattern = r"\b(?:{})\b".format("|".join(map(re.escape, words)))
    return re.sub(pattern, lambda match: f"{HIGHLIGHT_START}{match[0]}{HIGHLIGHT_END}", text, flags=re.IGNORECASE)


def _unmarked(text: str) -> str:
    return text.replace(HIGHLIGHT_START, "").replace(HIGHLIGHT_END, "")


def _fluent_values(pkg: dict[str, Any], field_name: str, lang: str) -> list[Any]:
    """Get the list of values of a (fluent) multi-value field."""
    value = pkg.get(field_name)
    if isinstance(value, dict):
        value = value.get(lang) or value.get(lang.split("_", 1)[0]) or value.get("en")
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",") if v.strip()]
    return value or []


def _vocab_item_label(item: Any, labels: dict[str, Any], lang: str) -> str:
    """Resolve one vocabulary value (choice ID string or API ``{"id", "label"}`` dict)."""
    if isinstance(item, dict):
        item_id = item.get("id") or item.get("value")
        if isinstance(item_id, Hashable) and item_id in labels:
            return tk.h.scheming_language_text(labels[item_id], lang)
        raw_label = item.get("label")
        if isinstance(raw_label, dict) and raw_label:
            base_lang = lang.split("_", 1)[0] if lang else ""
            if lang and lang not in raw_label and base_lang in raw_label:
                return str(raw_label[base_lang])
            return tk.h.scheming_language_text(raw_label, lang)
        return str(raw_label or item_id or "")
    if isinstance(item, Hashable) and item in labels:
        return tk.h.scheming_language_text(labels[item], lang)
    return tk.h.scheming_language_text(item, lang) if isinstance(item, str | dict) else str(item or "")


def _vocab_labels(pkg: dict[str, Any], field_name: str, lang: str) -> list[str]:
    """Resolve the localized labels of a controlled-vocabulary field."""
    value = _fluent_values(pkg, field_name, lang)
    if not value:
        return []

    choices = _field_choices(pkg.get("type") or "dataset", field_name)
    labels = {c["value"]: c.get("label", c["value"]) for c in choices}
    return [_vocab_item_label(v, labels, lang) for v in value]


def _field_choices(dataset_type: str, field_name: str) -> list[dict[str, Any]]:
    """Get the choices of a dataset schema field."""
    schema = tk.h.scheming_get_dataset_schema(dataset_type)
    if not schema:
        return []

    field = tk.h.scheming_field_by_name(schema["dataset_fields"], field_name)
    if not field:
        return []

    return tk.h.scheming_field_choices(field) or []


def _year(value: Any) -> str:
    return str(value)[:4] if value else ""


def _date(value: str | None) -> str:
    if not value:
        return ""
    return tk.h.localised_nice_date(tk.h.date_str_to_datetime(value), show_date=True, format="d MMM y")


def idb_theme_check_access(action: str, data_dict: dict[str, Any] | None = None) -> bool:
    """Like ``h.check_access``, but unknown auth functions or missing objects return False.

    ``h.check_access`` only catches ``NotAuthorized``. When the theme is
    deployed ahead of an extension that registers ``action``, or when an object
    is missing, CKAN raises ``ValueError`` / ``ObjectNotFound`` and the page 500s.
    """
    try:
        return bool(tk.h.check_access(action, data_dict or {}))
    except (ValueError, tk.ObjectNotFound):
        return False


def idb_theme_portal_text(section: str, lang: str | None = None) -> dict[str, Any]:
    """Return generic fallback copy for theme-level text blocks."""
    texts = {
        "organization": {
            "title": tk.h.humanize_entity_type("organization", "organization", "facet label") or _("Organizations"),
            "paragraphs": [
                _("Organizations are used to create, manage and publish datasets."),
            ],
        },
        "collection": {
            "title": tk.h.humanize_entity_type("group", "group", "facet label") or _("Groups"),
            "paragraphs": [
                _("Groups are used to create and manage collections of datasets."),
            ],
        },
        "home": {
            "title": _("DataHub"),
            "paragraphs": [
                _(
                    "The DataHub is the IDB's internal catalog for data used in analytical and knowledge work "
                    "across sectors and countries. It brings together datasets produced through operational "
                    "activities, technical cooperation, economic studies, and other sector work, as well as "
                    "external, proprietary, and institutionally acquired data. The catalog helps teams discover "
                    "available data and understand how it can be accessed."
                ),
            ],
        },
        "about": {
            "title": _("About"),
            "paragraphs": [
                _("CKAN is the world's leading open-source data portal platform."),
            ],
        },
    }

    return texts[section]
