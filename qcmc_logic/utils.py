from functools import lru_cache

import frappe
from frappe import _
from frappe.utils import flt


STOCK_ENTRY_WAREHOUSE_TYPE_EXEMPT_PURPOSES = {
    "Material Transfer for Manufacture",
    "Material Consumption for Manufacture",
}


def _site_cache_key():
    return getattr(frappe.local, "site", None)


@lru_cache(maxsize=256)
def _cached_table_exists(site, doctype):
    return frappe.db.table_exists(doctype)


def _table_exists(doctype):
    return _cached_table_exists(_site_cache_key(), doctype)


@lru_cache(maxsize=512)
def _cached_has_field(site, doctype, fieldname):
    return frappe.get_meta(doctype).has_field(fieldname)


def _has_field(doctype, fieldname):
    return _cached_has_field(_site_cache_key(), doctype, fieldname)


@frappe.whitelist()
def is_global_warehouse_access_enabled():
    if not _has_field("Stock Settings", "custom_enable_global_warehouse_access"):
        return False

    return bool(
        frappe.utils.cint(
            frappe.db.get_single_value(
                "Stock Settings",
                "custom_enable_global_warehouse_access",
            )
        )
    )


@frappe.whitelist()
def is_warehouse_type_restriction_enabled():
    if not _has_field("Stock Settings", "custom_restrict_source_target_warehouse_type"):
        return False

    return bool(
        frappe.utils.cint(
            frappe.db.get_single_value(
                "Stock Settings",
                "custom_restrict_source_target_warehouse_type",
            )
        )
    )


@frappe.whitelist()
def get_user_allowed_warehouses(
    user=None,
    require_transact=False,
    require_list_view=False,
    source=None,
):
    """Fetch effective warehouses for the given user.

    User-level Warehouse Access and Role Profile Warehouse Access are combined
    by default. ``source`` can restrict lookup to one access source.
    Rows in Allowed Warehouse grant selection access by default. When
    require_transact is true, only rows with allow_transact checked are returned.
    When require_list_view is true, only rows with allow_in_list_view checked
    are returned.
    """
    if not user:
        user = frappe.session.user

    if user == "Administrator":
        return _get_all_leaf_warehouses()

    access_conditions, values = _get_warehouse_access_conditions(user, source=source)
    if not access_conditions:
        return []

    conditions = [f"({' or '.join(access_conditions)})"]
    if frappe.utils.cint(require_transact):
        conditions.append("ifnull(aw.allow_transact, 0) = 1")
    if frappe.utils.cint(require_list_view):
        if _has_field("Allowed Warehouse", "allow_in_list_view"):
            conditions.append("ifnull(aw.allow_in_list_view, 0) = 1")
        else:
            conditions.append("ifnull(aw.allow_transact, 0) = 1")

    rows = frappe.db.sql(
        f"""
        select aw.warehouse
        from `tabAllowed Warehouse` aw
        where ifnull(aw.warehouse, '') != ''
            and {" and ".join(conditions)}
        group by aw.warehouse
        order by min(aw.idx), aw.warehouse
        """,
        values,
        as_list=True,
    )

    return [row[0] for row in rows]


def ensure_scanner_warehouse_access(user, warehouses, require_transact=False):
    """Enforce effective Warehouse Access for an authenticated scanner user.

    Scanner access comes only from the user's Role Profile Warehouse Access.
    Scanner reads require ``Allow in List View``; scanner mutations require
    ``Allow Transact``.
    """
    requested = {
        str(warehouse or "").strip()
        for warehouse in (warehouses or [])
        if str(warehouse or "").strip()
    }
    if not requested or user == "Administrator":
        return

    allowed = set(
        get_user_allowed_warehouses(
            user,
            require_transact=require_transact,
            require_list_view=not require_transact,
            source="Role Profile",
        )
    )
    denied = sorted(requested - allowed)
    if denied:
        action = "transact in" if require_transact else "access"
        frappe.throw(
            _("You are not allowed to {0} Warehouse(s): {1}.").format(
                action, ", ".join(denied)
            ),
            frappe.PermissionError,
        )


def _get_all_leaf_warehouses():
    rows = frappe.get_all(
        "Warehouse",
        filters={"is_group": 0},
        pluck="name",
        order_by="name",
    )
    return rows


def _get_user_role_profiles(user):
    if not user:
        user = frappe.session.user

    queries = [
        """
        select role_profile_name
        from `tabUser`
        where name = %(user)s
            and ifnull(role_profile_name, '') != ''
        """
    ]

    if _table_exists("User Role Profile"):
        queries.append(
            """
            select role_profile
            from `tabUser Role Profile`
            where parent = %(user)s
                and ifnull(role_profile, '') != ''
            """
        )

    role_profiles = [
        row[0]
        for row in frappe.db.sql(
            " union ".join(queries),
            {"user": user},
            as_list=True,
        )
    ]
    return list(dict.fromkeys(filter(None, role_profiles)))


def _get_warehouse_access_conditions(user=None, source=None):
    if not user:
        user = frappe.session.user

    conditions = []
    values = {"user": user}

    if source in (None, "User") and _table_exists("Warehouse Access"):
        conditions.append(
            """
            exists (
                select 1
                from `tabWarehouse Access` wa
                where wa.name = aw.parent
                    and wa.user = %(user)s
            )
            """
        )

    if source in (None, "Role Profile") and _table_exists(
        "Role Profile Warehouse Access"
    ):
        role_profiles = _get_user_role_profiles(user)
        if role_profiles:
            conditions.append(
                """
                exists (
                    select 1
                    from `tabRole Profile Warehouse Access` rpwa
                    where rpwa.name = aw.parent
                        and rpwa.role_profile in %(role_profiles)s
                )
                """
            )
            values["role_profiles"] = tuple(role_profiles)

    return conditions, values


def _get_effective_warehouse_access_names(user=None, source=None):
    if not user:
        user = frappe.session.user

    access_names = []

    if source in (None, "User") and _table_exists("Warehouse Access"):
        access_names.extend(
            frappe.get_all(
                "Warehouse Access",
                filters={"user": user},
                pluck="name",
            )
        )

    if source in (None, "Role Profile") and _table_exists(
        "Role Profile Warehouse Access"
    ):
        role_profiles = _get_user_role_profiles(user)
        if role_profiles:
            access_names.extend(
                frappe.get_all(
                    "Role Profile Warehouse Access",
                    filters={"role_profile": ["in", role_profiles]},
                    pluck="name",
                )
            )

    return list(dict.fromkeys(access_names))


def _get_allowed_warehouse_filters(
    user=None,
    require_transact=False,
    is_default=False,
    source=None,
):
    access_names = _get_effective_warehouse_access_names(user, source=source)
    if not access_names:
        return None

    filters = {"parent": ["in", access_names]}
    if frappe.utils.cint(require_transact):
        filters["allow_transact"] = 1
    if frappe.utils.cint(is_default):
        filters["is_default"] = 1

    return filters


def _get_default_warehouse_from_source(user=None, require_transact=False, source=None):
    filters = _get_allowed_warehouse_filters(
        user,
        require_transact=require_transact,
        is_default=True,
        source=source,
    )
    if not filters:
        return None

    defaults = frappe.get_all(
        "Allowed Warehouse",
        filters=filters,
        pluck="warehouse",
        order_by="idx",
        limit_page_length=1,
    )

    return defaults[0] if defaults else None


@frappe.whitelist()
def has_warehouse_access(user=None):
    if not user:
        user = frappe.session.user
    if user == "Administrator":
        return False
    return bool(_get_effective_warehouse_access_names(user))


@frappe.whitelist()
def get_user_allowed_inventory_groups(user=None, require_transact=False):
    """Fetch effective inventory group access for the given user.

    Missing Inventory Group Access means unrestricted access, so this can be
    rolled out role profile by role profile without blocking older users.
    """
    if not user:
        user = frappe.session.user

    access_conditions, values = _get_inventory_group_access_conditions(user)
    if not access_conditions:
        return []

    conditions = [f"({' or '.join(access_conditions)})"]
    if frappe.utils.cint(require_transact):
        conditions.append("ifnull(aig.allow_transact, 0) = 1")

    rows = frappe.db.sql(
        f"""
        select aig.inventory_group
        from `tabAllowed Inventory Group` aig
        where ifnull(aig.inventory_group, '') != ''
            and {" and ".join(conditions)}
        group by aig.inventory_group
        order by min(aig.idx), aig.inventory_group
        """,
        values,
        as_list=True,
    )

    return [row[0] for row in rows]


def _get_inventory_group_access_conditions(user=None, source=None):
    if not user:
        user = frappe.session.user

    conditions = []
    values = {"user": user}

    if source in (None, "User") and _table_exists("Inventory Group Access"):
        conditions.append(
            """
            exists (
                select 1
                from `tabInventory Group Access` iga
                where iga.name = aig.parent
                    and iga.user = %(user)s
            )
            """
        )

    if source in (None, "Role Profile") and _table_exists(
        "Role Profile Inventory Group Access"
    ):
        role_profiles = _get_user_role_profiles(user)
        if role_profiles:
            conditions.append(
                """
                exists (
                    select 1
                    from `tabRole Profile Inventory Group Access` rpiga
                    where rpiga.name = aig.parent
                        and rpiga.role_profile in %(role_profiles)s
                )
                """
            )
            values["role_profiles"] = tuple(role_profiles)

    return conditions, values


def _get_effective_inventory_group_access_names(user=None, source=None):
    if not user:
        user = frappe.session.user

    access_names = []

    if source in (None, "User") and _table_exists("Inventory Group Access"):
        access_names.extend(
            frappe.get_all(
                "Inventory Group Access",
                filters={"user": user},
                pluck="name",
            )
        )

    if source in (None, "Role Profile") and _table_exists(
        "Role Profile Inventory Group Access"
    ):
        role_profiles = _get_user_role_profiles(user)
        if role_profiles:
            access_names.extend(
                frappe.get_all(
                    "Role Profile Inventory Group Access",
                    filters={"role_profile": ["in", role_profiles]},
                    pluck="name",
                )
            )

    return list(dict.fromkeys(access_names))


def _get_allowed_inventory_group_filters(
    user=None,
    require_transact=False,
    is_default=False,
    source=None,
):
    if not user:
        user = frappe.session.user

    access_names = _get_effective_inventory_group_access_names(user, source=source)
    if not access_names:
        return None

    filters = {"parent": ["in", access_names]}
    if frappe.utils.cint(require_transact):
        filters["allow_transact"] = 1
    if frappe.utils.cint(is_default):
        filters["is_default"] = 1

    return filters


def _get_default_inventory_group_from_source(user=None, require_transact=False, source=None):
    filters = _get_allowed_inventory_group_filters(
        user,
        require_transact=require_transact,
        is_default=True,
        source=source,
    )
    if not filters:
        return None

    defaults = frappe.get_all(
        "Allowed Inventory Group",
        filters=filters,
        pluck="inventory_group",
        order_by="idx",
        limit_page_length=1,
    )

    return defaults[0] if defaults else None


@frappe.whitelist()
def has_inventory_group_access(user=None):
    if not user:
        user = frappe.session.user
    return bool(_get_effective_inventory_group_access_names(user))


@frappe.whitelist()
def get_inventory_group_item_query_filter(user=None, require_transact=True):
    if not user:
        user = frappe.session.user
    if not has_inventory_group_access(user):
        return {}

    allowed_inventory_groups = get_user_allowed_inventory_groups(
        user,
        require_transact=require_transact,
    )
    if not allowed_inventory_groups:
        return {"name": ["in", []]}

    return {"custom_inventory_group": ["in", allowed_inventory_groups]}


@frappe.whitelist()
def check_inventory_group_access(user, inventory_group, require_transact=False):
    if not has_inventory_group_access(user):
        return True

    allowed = get_user_allowed_inventory_groups(
        user,
        require_transact=require_transact,
    )
    return inventory_group in allowed


@frappe.whitelist()
def check_item_inventory_group_access(user, item_code, require_transact=False):
    if not has_inventory_group_access(user):
        return True

    inventory_group = frappe.db.get_value("Item", item_code, "custom_inventory_group")
    if not inventory_group:
        return False

    return check_inventory_group_access(
        user,
        inventory_group,
        require_transact=require_transact,
    )


@frappe.whitelist()
def get_default_inventory_group_for_user(user=None, require_transact=False):
    if not _table_exists("Allowed Inventory Group"):
        return None

    user_default = _get_default_inventory_group_from_source(
        user,
        require_transact=require_transact,
        source="User",
    )
    if user_default:
        return user_default

    return _get_default_inventory_group_from_source(
        user,
        require_transact=require_transact,
        source="Role Profile",
    )


@frappe.whitelist()
def check_warehouse_access(user, warehouse, require_transact=False):
    if user == "Administrator":
        return True

    if not has_warehouse_access(user):
        return True

    allowed = get_user_allowed_warehouses(user, require_transact=require_transact)
    return warehouse in allowed


@frappe.whitelist()
def get_default_warehouse_for_user(user=None, require_transact=False):
    if not user:
        user = frappe.session.user

    if user == "Administrator":
        return None

    if not _has_field("Allowed Warehouse", "is_default"):
        return None

    user_default = _get_default_warehouse_from_source(
        user,
        require_transact=require_transact,
        source="User",
    )
    if user_default:
        return user_default

    return _get_default_warehouse_from_source(
        user,
        require_transact=require_transact,
        source="Role Profile",
    )


@frappe.whitelist()
def get_default_company_from_default_warehouse(user=None, require_transact=False):
    default_warehouse = get_default_warehouse_for_user(
        user=user,
        require_transact=require_transact,
    )
    if not default_warehouse:
        return None

    return _get_warehouse_company(default_warehouse)


@frappe.whitelist()
def get_default_company_from_role_profile_default_warehouse(user=None, require_transact=False):
    if not user:
        user = frappe.session.user

    if user == "Administrator":
        return None

    if not _has_field("Allowed Warehouse", "is_default"):
        return None

    default_warehouse = _get_default_warehouse_from_source(
        user,
        require_transact=require_transact,
        source="Role Profile",
    )
    if not default_warehouse:
        return None

    return _get_warehouse_company(default_warehouse)


def _get_warehouse_company(warehouse):
    if not warehouse:
        return None
    return _get_warehouse_values(warehouse, ["company"]).get("company")


def _get_warehouse_type(warehouse):
    if not warehouse:
        return None
    return _get_warehouse_values(warehouse, ["warehouse_type"]).get("warehouse_type")


def _get_warehouse_is_province(warehouse):
    if not warehouse:
        return 0
    return frappe.utils.cint(
        _get_warehouse_values(warehouse, ["custom_is_province"]).get("custom_is_province")
    )


def _is_same_location_provincial_transfer(source_warehouse, target_warehouse):
    if not source_warehouse or not target_warehouse:
        return False

    source = _get_warehouse_values(
        source_warehouse, ["custom_is_province", "custom_location"]
    )
    target = _get_warehouse_values(
        target_warehouse, ["custom_is_province", "custom_location"]
    )
    source_location = source.get("custom_location")
    return bool(
        frappe.utils.cint(source.get("custom_is_province"))
        and frappe.utils.cint(target.get("custom_is_province"))
        and source_location
        and source_location == target.get("custom_location")
    )


def is_same_location_provincial_transfer(source_warehouse, target_warehouse):
    return _is_same_location_provincial_transfer(source_warehouse, target_warehouse)


def _get_warehouse_values(warehouse, fields):
    if not warehouse:
        return {}

    values = frappe.get_cached_value("Warehouse", warehouse, fields, as_dict=True)
    return values or {}


def _has_material_request_serving_warehouses():
    if not _has_field("Warehouse", "custom_can_serve_material_requests"):
        return False

    return bool(
        frappe.db.exists(
            "Warehouse",
            {
                "is_group": 0,
                "custom_can_serve_material_requests": 1,
            },
        )
    )


def _stock_entry_should_restrict_warehouse_type(purpose):
    return (
        is_warehouse_type_restriction_enabled()
        and purpose not in STOCK_ENTRY_WAREHOUSE_TYPE_EXEMPT_PURPOSES
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_allowed_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    """Generic Warehouse link query backed by Warehouse Access."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    require_transact = frappe.utils.cint(filters.get("require_transact"))
    allowed_warehouses = get_user_allowed_warehouses(user, require_transact=require_transact)
    if not allowed_warehouses:
        return []

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where w.is_group = 0
            and w.name in %(allowed_warehouses)s
            and w.`{searchfield}` like %(txt)s
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        {
            "allowed_warehouses": tuple(allowed_warehouses),
            "txt": f"%{txt}%",
            "start": start,
            "page_len": page_len,
        },
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_stock_entry_source_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    target_warehouse = filters.get("target_warehouse")
    purpose = filters.get("purpose")
    allowed_warehouses = get_user_allowed_warehouses(user, require_transact=True)
    if not allowed_warehouses:
        return []

    conditions = [
        "w.is_group = 0",
        "w.name in %(allowed_warehouses)s",
        f"w.`{searchfield}` like %(txt)s",
    ]
    values = {
        "allowed_warehouses": tuple(allowed_warehouses),
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    if target_warehouse:
        conditions.append("w.name != %(target_warehouse)s")
        values["target_warehouse"] = target_warehouse

        target_warehouse_type = _get_warehouse_type(target_warehouse)
        if _stock_entry_should_restrict_warehouse_type(purpose) and target_warehouse_type:
            conditions.append("w.warehouse_type = %(target_warehouse_type)s")
            values["target_warehouse_type"] = target_warehouse_type

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_stock_entry_target_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    source_warehouse = filters.get("source_warehouse")
    purpose = filters.get("purpose")
    allowed_warehouses = get_user_allowed_warehouses(user, require_transact=True)
    if not allowed_warehouses:
        return []

    conditions = [
        "w.is_group = 0",
        "w.name in %(allowed_warehouses)s",
        f"w.`{searchfield}` like %(txt)s",
    ]
    values = {
        "allowed_warehouses": tuple(allowed_warehouses),
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    if source_warehouse:
        conditions.append("w.name != %(source_warehouse)s")
        values["source_warehouse"] = source_warehouse

        source_warehouse_type = _get_warehouse_type(source_warehouse)
        if _stock_entry_should_restrict_warehouse_type(purpose) and source_warehouse_type:
            conditions.append("w.warehouse_type = %(source_warehouse_type)s")
            values["source_warehouse_type"] = source_warehouse_type

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_allowed_item_query(doctype, txt, searchfield, start, page_len, filters):
    """Item link query filtered by transact-allowed Inventory Groups.

    Users without Inventory Group Access records are unrestricted for rollout.
    """
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    require_transact = frappe.utils.cint(filters.get("require_transact", 1))
    inventory_group = filters.get("inventory_group")
    conditions = [
        f"i.`{searchfield}` like %(txt)s",
        "ifnull(i.disabled, 0) = 0",
    ]
    values = {
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    if has_inventory_group_access(user):
        allowed_inventory_groups = get_user_allowed_inventory_groups(
            user,
            require_transact=require_transact,
        )
        if not allowed_inventory_groups:
            return []

        conditions.append("i.custom_inventory_group in %(allowed_inventory_groups)s")
        values["allowed_inventory_groups"] = tuple(allowed_inventory_groups)

    if inventory_group:
        conditions.append("i.custom_inventory_group = %(inventory_group)s")
        values["inventory_group"] = inventory_group

    return frappe.db.sql(
        f"""
        select i.name, i.item_name
        from `tabItem` i
        where {" and ".join(conditions)}
        order by i.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_material_request_source_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    """Warehouses that can serve Material Transfer requests.

    Requesters may ask stock from a serving warehouse, but this does not grant
    authority to issue stock from that warehouse. Issuing is enforced on the
    Warehouse Transfer source warehouse.
    """
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    target_warehouse = filters.get("target_warehouse")
    conditions = [
        "w.is_group = 0",
        f"w.`{searchfield}` like %(txt)s",
        "ifnull(w.custom_is_province, 0) = 0",
    ]
    values = {
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    if _has_material_request_serving_warehouses():
        conditions.append("ifnull(w.custom_can_serve_material_requests, 0) = 1")

    if target_warehouse:
        conditions.append("w.name != %(target_warehouse)s")
        values["target_warehouse"] = target_warehouse

        target_values = _get_warehouse_values(
            target_warehouse,
            ["custom_is_province", "warehouse_type"],
        )
        target_is_province = frappe.utils.cint(target_values.get("custom_is_province"))
        target_warehouse_type = target_values.get("warehouse_type")
        if (
            is_warehouse_type_restriction_enabled()
            and not target_is_province
            and target_warehouse_type
        ):
            conditions.append("w.warehouse_type = %(target_warehouse_type)s")
            values["target_warehouse_type"] = target_warehouse_type

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_source_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    """Link query for Warehouse Transfer source warehouses.

    Source warehouses are limited to Warehouse Access rows where the current
    user is allowed to transact, matching the server-side transfer validation.
    """
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    target_warehouse = filters.get("target_warehouse")
    transfer_type = filters.get("transfer_type")
    allowed_warehouses = get_user_allowed_warehouses(user, require_transact=True)
    if not allowed_warehouses:
        return []

    conditions = [
        "w.is_group = 0",
        "w.name in %(allowed_warehouses)s",
        f"w.`{searchfield}` like %(txt)s",
    ]
    values = {
        "allowed_warehouses": tuple(allowed_warehouses),
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    if target_warehouse:
        conditions.append("w.name != %(target_warehouse)s")
        values["target_warehouse"] = target_warehouse

        target_values = _get_warehouse_values(
            target_warehouse,
            ["company", "warehouse_type", "custom_is_province", "custom_location"],
        )
        target_company = target_values.get("company")
        target_warehouse_type = target_values.get("warehouse_type")
        target_is_province = frappe.utils.cint(target_values.get("custom_is_province"))

        if transfer_type == "Warehouse Transfer":
            if target_company:
                conditions.append("w.company = %(target_company)s")
                values["target_company"] = target_company
            if target_warehouse_type:
                conditions.append("w.warehouse_type = %(target_warehouse_type)s")
                values["target_warehouse_type"] = target_warehouse_type
            conditions.append("ifnull(w.custom_is_province, 0) = 0")
        elif transfer_type == "Intercompany Warehouse Transfer":
            if target_company:
                conditions.append("w.company != %(target_company)s")
                values["target_company"] = target_company
            if target_warehouse_type:
                conditions.append("w.warehouse_type = %(target_warehouse_type)s")
                values["target_warehouse_type"] = target_warehouse_type
            if target_is_province:
                if not target_values.get("custom_location"):
                    return []
                conditions.extend(
                    [
                        "ifnull(w.custom_is_province, 0) = 1",
                        "w.custom_location = %(target_location)s",
                    ]
                )
                values["target_location"] = target_values.get("custom_location")
            else:
                conditions.append("ifnull(w.custom_is_province, 0) = 0")
        elif transfer_type == "Provincial Warehouse Transfer":
            if not target_is_province:
                return []

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_target_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    """Link query for Warehouse Transfer target warehouses.

    Target selection is based on transfer rules only. Warehouse Access is used
    later to validate who can create from the source or receive at the target.
    """
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    source_warehouse = filters.get("source_warehouse")
    transfer_type = filters.get("transfer_type")

    if not transfer_type:
        return []

    conditions = [
        "w.is_group = 0",
        f"w.`{searchfield}` like %(txt)s",
    ]
    values = {
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    source_company = None
    source_warehouse_type = None
    if source_warehouse:
        source_values = _get_warehouse_values(
            source_warehouse,
            ["company", "warehouse_type", "custom_is_province", "custom_location"],
        )
        source_company = source_values.get("company")
        source_warehouse_type = source_values.get("warehouse_type")
        conditions.append("w.name != %(source_warehouse)s")
        values["source_warehouse"] = source_warehouse

    if transfer_type == "Intercompany Warehouse Transfer":
        if not source_warehouse:
            return []
        if source_company:
            conditions.append("w.company != %(source_company)s")
            values["source_company"] = source_company
        if source_warehouse_type:
            conditions.append("w.warehouse_type = %(source_warehouse_type)s")
            values["source_warehouse_type"] = source_warehouse_type
        if frappe.utils.cint(source_values.get("custom_is_province")):
            if not source_values.get("custom_location"):
                return []
            conditions.extend(
                [
                    "ifnull(w.custom_is_province, 0) = 1",
                    "w.custom_location = %(source_location)s",
                ]
            )
            values["source_location"] = source_values.get("custom_location")
        else:
            conditions.append("ifnull(w.custom_is_province, 0) = 0")
    elif transfer_type == "Warehouse Transfer":
        if not source_warehouse:
            return []
        if source_company:
            conditions.append("w.company = %(source_company)s")
            values["source_company"] = source_company
        if source_warehouse_type:
            conditions.append("w.warehouse_type = %(source_warehouse_type)s")
            values["source_warehouse_type"] = source_warehouse_type
        conditions.append("ifnull(w.custom_is_province, 0) = 0")
    elif transfer_type == "Provincial Warehouse Transfer":
        conditions.append("ifnull(w.custom_is_province, 0) = 1")

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_material_request_target_warehouse_query(doctype, txt, searchfield, start, page_len, filters):
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    filters = frappe._dict(filters or {})
    user = filters.get("user") or frappe.session.user
    allowed_warehouses = get_user_allowed_warehouses(user, require_transact=True)
    if not allowed_warehouses:
        return []

    conditions = [
        "w.is_group = 0",
        "w.name in %(allowed_warehouses)s",
        f"w.`{searchfield}` like %(txt)s",
    ]
    values = {
        "allowed_warehouses": tuple(allowed_warehouses),
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }

    return frappe.db.sql(
        f"""
        select w.name, w.warehouse_name
        from `tabWarehouse` w
        where {" and ".join(conditions)}
        order by w.name
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_possible_material_request_query(doctype, txt, searchfield, start, page_len, filters):
    filters = frappe._dict(filters or {})
    source_warehouse = filters.get("source_warehouse")
    target_warehouse = filters.get("target_warehouse")
    values = {
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    }
    conditions = [
        "mr.docstatus = 1",
        "mr.material_request_type = 'Material Transfer'",
        f"mr.`{searchfield}` like %(txt)s",
    ]

    if source_warehouse:
        conditions.append("(mr.set_from_warehouse = %(source_warehouse)s or mr.set_from_warehouse is null or mr.set_from_warehouse = '')")
        values["source_warehouse"] = source_warehouse
    if target_warehouse:
        conditions.append("(mr.set_warehouse = %(target_warehouse)s or mr.set_warehouse is null or mr.set_warehouse = '')")
        values["target_warehouse"] = target_warehouse

    return frappe.db.sql(
        f"""
        select mr.name, mr.transaction_date, mr.company
        from `tabMaterial Request` mr
        where {" and ".join(conditions)}
        order by mr.transaction_date desc, mr.modified desc
        limit %(start)s, %(page_len)s
        """,
        values,
    )


@frappe.whitelist()
def get_material_request_transfer_items(material_request):
    if not material_request:
        frappe.throw("Material Request is required.")

    mr = frappe.db.get_value(
        "Material Request",
        material_request,
        ["docstatus", "material_request_type", "status", "custom_replenishment_history"],
        as_dict=True,
    )
    if not mr:
        frappe.throw(f"Material Request {material_request} does not exist.")
    if mr.docstatus != 1:
        frappe.throw(f"Material Request {material_request} must be submitted.")
    if mr.material_request_type != "Material Transfer":
        frappe.throw(f"Material Request {material_request} must be a Material Transfer request.")

    if mr.status in ("Cancelled", "Stopped", "Closed"):
        frappe.throw(f"Material Request {material_request} is closed or cancelled.")
    item_fields = ["name", "item_code", "item_name", "stock_uom", "qty", "stock_qty", "ordered_qty", "warehouse"]
    if _has_field("Material Request Item", "from_warehouse"):
        item_fields.append("from_warehouse")

    return frappe.get_all(
        "Material Request Item",
        filters={"parent": material_request},
        fields=item_fields,
        order_by="idx",
    )


def _get_material_request_warehouses(material_request):
    mr = frappe.db.get_value(
        "Material Request",
        material_request,
        ["set_from_warehouse", "set_warehouse"],
        as_dict=True,
    ) or {}
    if mr.set_from_warehouse or mr.set_warehouse:
        return mr.set_from_warehouse, mr.set_warehouse

    item_fields = ["warehouse"]
    if _has_field("Material Request Item", "from_warehouse"):
        item_fields.insert(0, "from_warehouse")

    item_warehouses = frappe.get_all(
        "Material Request Item",
        filters={"parent": material_request},
        fields=item_fields,
        order_by="idx",
    )
    for row in item_warehouses:
        from_warehouse = row.get("from_warehouse")
        if from_warehouse or row.warehouse:
            return from_warehouse, row.warehouse

    return None, None


def _validate_transfer_picker_context(transfer_type, source_warehouse, target_warehouse):
    if not transfer_type or not source_warehouse or not target_warehouse:
        frappe.throw("Select Transfer Type, Source Warehouse, and Target Warehouse first.")

    if source_warehouse == target_warehouse:
        frappe.throw("Source Warehouse and Target Warehouse cannot be the same.")

    source_values = _get_warehouse_values(
        source_warehouse,
        ["company", "warehouse_type"],
    )
    target_values = _get_warehouse_values(
        target_warehouse,
        ["company", "warehouse_type"],
    )
    source_company = source_values.get("company")
    target_company = target_values.get("company")
    source_warehouse_type = source_values.get("warehouse_type")
    target_warehouse_type = target_values.get("warehouse_type")
    source_is_province = _get_warehouse_is_province(source_warehouse)
    target_is_province = _get_warehouse_is_province(target_warehouse)

    if transfer_type == "Warehouse Transfer":
        if source_company != target_company:
            frappe.throw("Warehouse Transfer requires source and target warehouses from the same company.")
        if source_warehouse_type != target_warehouse_type:
            frappe.throw("Warehouse Transfer requires source and target warehouses with the same warehouse type.")
        if target_is_province:
            frappe.throw("Warehouse Transfer cannot use a provincial target warehouse.")
    elif transfer_type == "Intercompany Warehouse Transfer":
        if source_company == target_company:
            frappe.throw("Intercompany Warehouse Transfer requires warehouses from different companies.")
        if source_warehouse_type != target_warehouse_type:
            frappe.throw("Intercompany Warehouse Transfer requires source and target warehouses with the same warehouse type.")
        if source_is_province and target_is_province and not (
            _is_same_location_provincial_transfer(source_warehouse, target_warehouse)
        ):
            frappe.throw(
                "Intercompany transfers between provincial warehouses require the same Location."
            )
    elif transfer_type == "Provincial Warehouse Transfer":
        if not target_is_province:
            frappe.throw("Provincial Warehouse Transfer requires a provincial target warehouse.")


def _can_serve_material_requests(warehouse):
    if not warehouse:
        return False

    if _get_warehouse_is_province(warehouse):
        return False

    if _has_material_request_serving_warehouses():
        return bool(
            frappe.utils.cint(
                _get_warehouse_values(
                    warehouse,
                    ["custom_can_serve_material_requests"],
                ).get("custom_can_serve_material_requests")
            )
        )

    return True


def _validate_material_request_source_warehouse(source_warehouse):
    if source_warehouse and not _can_serve_material_requests(source_warehouse):
        frappe.throw(
            "{0} cannot serve Material Transfer requests.".format(
                frappe.bold(source_warehouse)
            )
        )


@frappe.whitelist()
def get_provincial_sales_order_supply_items(sales_order):
    """Return undelivered Sales Order demand eligible for provincial plant supply."""
    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")
    if so.docstatus != 1 or so.status in ("Closed", "Cancelled"):
        frappe.throw("Select an open, submitted Sales Order.")
    target_warehouse = _get_sales_order_provincial_warehouse(so)
    if not target_warehouse or not _get_warehouse_is_province(target_warehouse):
        frappe.throw("The customer must have an assigned provincial warehouse for this company.")

    allowed = set(get_user_allowed_warehouses(frappe.session.user, require_transact=True))
    if frappe.session.user != "Administrator" and target_warehouse not in allowed:
        frappe.throw("You are not allowed to transact for this provincial branch warehouse.")

    rows = []
    for item in so.items:
        if flt(item.qty) - flt(item.delivered_qty) <= 0:
            continue
        already_requested = frappe.db.sql(
            """
            select coalesce(sum(mri.stock_qty), 0)
            from `tabMaterial Request Item` mri
            inner join `tabMaterial Request` mr on mr.name = mri.parent
            where mr.docstatus < 2 and mr.status not in ('Cancelled', 'Stopped', 'Closed')
                and mri.sales_order = %s and mri.sales_order_item = %s
            """,
            (so.name, item.name),
        )[0][0]
        stock_remaining = max(
            0,
            flt(item.stock_qty) - (flt(item.delivered_qty) * (flt(item.conversion_factor) or 1)),
        )
        outstanding = max(0, stock_remaining - flt(already_requested))
        if outstanding:
            rows.append({
                "sales_order_item": item.name,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "uom": item.stock_uom,
                "stock_qty": outstanding,
                "warehouse": target_warehouse,
            })

    return {"target_warehouse": target_warehouse, "items": rows}


def _get_customer_company_default_warehouse(customer, company):
    from qcmc_logic.customs.customer_warehouse_defaults import get_customer_company_default_warehouse
    return get_customer_company_default_warehouse(customer, company)


def _get_sales_order_provincial_warehouse(sales_order):
    """Use customer assignment first, then an explicit SO branch warehouse."""
    target = _get_customer_company_default_warehouse(sales_order.customer, sales_order.company)
    if target:
        return target
    explicit = {
        warehouse for warehouse in (
            sales_order.get("set_warehouse"),
            *(row.get("warehouse") for row in sales_order.get("items") or []),
        ) if warehouse
    }
    if len(explicit) != 1:
        return None
    target = next(iter(explicit))
    if not _get_warehouse_is_province(target):
        return None
    return target


@frappe.whitelist()
def make_provincial_material_request_from_sales_order(sales_order, source_warehouse, items):
    """Create an SO-linked Material Transfer request for explicitly selected quantities."""
    if isinstance(items, str):
        items = frappe.parse_json(items)
    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")
    if so.docstatus != 1 or so.status in ("Closed", "Cancelled"):
        frappe.throw("Select an open, submitted Sales Order.")
    target_warehouse = _get_sales_order_provincial_warehouse(so)
    if not target_warehouse or not _get_warehouse_is_province(target_warehouse):
        frappe.throw("The customer must have an assigned provincial warehouse for this company.")
    _validate_source_warehouse_transact_access(source_warehouse)
    _validate_material_request_source_warehouse(source_warehouse)
    source_company = _get_warehouse_company(source_warehouse)
    target_company = _get_warehouse_company(target_warehouse)
    if not items:
        frappe.throw("Select at least one Sales Order item and quantity.")

    if source_warehouse == target_warehouse:
        frappe.throw("Supplying and provincial warehouses must be different.")
    source_values = _get_warehouse_values(source_warehouse, ["company", "warehouse_type", "custom_is_province", "custom_location"])
    target_values = _get_warehouse_values(target_warehouse, ["company", "warehouse_type", "custom_is_province", "custom_location"])
    if source_values.get("custom_is_province"):
        frappe.throw("A provincial warehouse cannot serve as the supplying plant.")
    if source_values.get("warehouse_type") != target_values.get("warehouse_type"):
        frappe.throw("Supplying and provincial warehouses must have the same warehouse type.")
    if (
        source_company != target_company
        and source_values.get("custom_is_province")
        and target_values.get("custom_is_province")
        and source_values.get("custom_location") != target_values.get("custom_location")
    ):
        frappe.throw("Intercompany provincial transfers require warehouses at the same location.")

    eligible = {row["sales_order_item"]: row for row in get_provincial_sales_order_supply_items(sales_order)["items"]}
    selected_by_item = {}
    for selection in items:
        if selection.get("sales_order_item") not in eligible:
            frappe.throw(f"Sales Order Item {selection.get('sales_order_item')} is not eligible for supply.")
        if flt(selection.get("qty")) <= 0:
            frappe.throw("Requested quantities must be greater than zero.")
        selected_by_item[selection.get("sales_order_item")] = (
            selected_by_item.get(selection.get("sales_order_item"), 0) + flt(selection.get("qty"))
        )
    mr = frappe.new_doc("Material Request")
    mr.company = so.company
    mr.material_request_type = "Material Transfer"
    mr.set_from_warehouse = source_warehouse
    mr.set_warehouse = target_warehouse
    for selection in items:
        so_item_name = selection.get("sales_order_item")
        source = eligible.get(so_item_name)
        qty = flt(selection.get("qty"))
        if not source or qty > flt(source["stock_qty"]):
            frappe.throw(f"Invalid or excessive quantity for Sales Order Item {so_item_name}.")
        so_item = next(row for row in so.items if row.name == so_item_name)
        factor = flt(so_item.conversion_factor) or 1
        if selected_by_item[so_item_name] > flt(source["stock_qty"]):
            frappe.throw(f"Selected quantities exceed outstanding demand for Sales Order Item {so_item_name}.")
        mr.append("items", {
            "item_code": so_item.item_code,
            "item_name": so_item.item_name,
            "qty": qty / factor,
            "uom": so_item.uom,
            "stock_uom": so_item.stock_uom,
            "conversion_factor": factor,
            "warehouse": target_warehouse,
            "from_warehouse": source_warehouse,
            "sales_order": so.name,
            "sales_order_item": so_item.name,
            "schedule_date": so_item.delivery_date,
        })
    mr.insert()
    return mr


def _can_transact_from_warehouse(source_warehouse, user=None):
    if not source_warehouse:
        return False
    if (user or frappe.session.user) == "Administrator":
        return True

    return source_warehouse in get_user_allowed_warehouses(
        user or frappe.session.user,
        require_transact=True,
    )


def _validate_source_warehouse_transact_access(source_warehouse, user=None):
    if not _can_transact_from_warehouse(source_warehouse, user=user):
        frappe.throw("You are not allowed to create transfers from this source warehouse.")


@frappe.whitelist()
def can_create_warehouse_transfer_from_material_request(material_request, user=None):
    source_warehouse, target_warehouse = _get_material_request_warehouses(material_request)
    if not source_warehouse or not target_warehouse:
        return False

    return (
        _can_transact_from_warehouse(source_warehouse, user=user)
        and _can_serve_material_requests(source_warehouse)
    )


@frappe.whitelist()
def get_possible_material_transfer_requests(transfer_type=None, source_warehouse=None, target_warehouse=None):
    _validate_transfer_picker_context(transfer_type, source_warehouse, target_warehouse)
    _validate_source_warehouse_transact_access(source_warehouse)
    _validate_material_request_source_warehouse(source_warehouse)

    filters = {
        "docstatus": 1,
        "material_request_type": "Material Transfer",
    }

    requests = frappe.get_all(
        "Material Request",
        filters=filters,
        fields=["name", "transaction_date", "company", "set_from_warehouse", "set_warehouse", "status", "custom_replenishment_history"],
        order_by="transaction_date desc, modified desc",
        limit_page_length=100,
    )

    possible = []
    for mr in requests:
        if mr.status in ("Cancelled", "Stopped", "Closed"):
            continue
        source, target = _get_material_request_warehouses(mr.name)
        if source != source_warehouse:
            continue
        if target != target_warehouse:
            continue

        mr.source_warehouse = source
        mr.target_warehouse = target
        possible.append(mr)

    return possible


@frappe.whitelist()
def get_material_transfer_requests_for_warehouse_transfer(
    material_requests,
    transfer_type=None,
    source_warehouse=None,
    target_warehouse=None,
):
    if isinstance(material_requests, str):
        material_requests = frappe.parse_json(material_requests)

    if not material_requests:
        frappe.throw("Select at least one Material Request.")

    _validate_transfer_picker_context(transfer_type, source_warehouse, target_warehouse)
    _validate_source_warehouse_transact_access(source_warehouse)
    _validate_material_request_source_warehouse(source_warehouse)

    rows = []

    for material_request in material_requests:
        mr = frappe.db.get_value(
            "Material Request",
            material_request,
            ["docstatus", "material_request_type", "company"],
            as_dict=True,
        )
        if not mr:
            frappe.throw(f"Material Request {material_request} does not exist.")
        if mr.docstatus != 1:
            frappe.throw(f"Material Request {material_request} must be submitted.")
        if mr.material_request_type != "Material Transfer":
            frappe.throw(f"Material Request {material_request} must be a Material Transfer request.")

        mr_source, mr_target = _get_material_request_warehouses(material_request)
        if mr_source != source_warehouse or mr_target != target_warehouse:
            frappe.throw(
                f"Material Request {material_request} does not match the selected source and target warehouses."
            )

        for item in get_material_request_transfer_items(material_request):
            precision = frappe.get_meta("Material Request Item").get_field("ordered_qty").precision or 3
            remaining_qty = max(
                0,
                flt(item.stock_qty, precision) - flt(item.ordered_qty, precision),
            )
            if remaining_qty <= 0:
                continue
            rows.append({
                "item_code": item.item_code,
                "item_name": item.item_name,
                "uom": item.stock_uom,
                "issued_qty": remaining_qty,
                "received_qty": 0,
                "reference_doc": "",
                "material_request": material_request,
                "material_request_item": item.name,
            })

    return {
        "source_warehouse": source_warehouse,
        "target_warehouse": target_warehouse,
        "items": rows,
    }


@frappe.whitelist()
def make_stock_entry_from_material_request(source_name, target_doc=None):
    mr_type = frappe.db.get_value("Material Request", source_name, "material_request_type")
    if mr_type == "Material Transfer":
        return make_warehouse_transfer_from_material_request(source_name, target_doc=target_doc)

    from erpnext.stock.doctype.material_request.material_request import make_stock_entry

    return make_stock_entry(source_name, target_doc=target_doc)


@frappe.whitelist()
def make_warehouse_transfer_from_material_request(source_name, target_doc=None):
    if not source_name:
        frappe.throw("Material Request is required.")

    mr = frappe.get_doc("Material Request", source_name)
    if mr.docstatus != 1:
        frappe.throw(f"Material Request {source_name} must be submitted.")
    if mr.material_request_type != "Material Transfer":
        frappe.throw(f"Material Request {source_name} must be a Material Transfer request.")

    source_warehouse, target_warehouse = _get_material_request_warehouses(source_name)
    if not source_warehouse or not target_warehouse:
        frappe.throw("Material Request must have source and target warehouses.")

    _validate_source_warehouse_transact_access(source_warehouse)
    _validate_material_request_source_warehouse(source_warehouse)

    transfer_type = _get_transfer_type_for_warehouses(source_warehouse, target_warehouse)
    _validate_transfer_picker_context(transfer_type, source_warehouse, target_warehouse)

    target = frappe.get_doc(frappe.parse_json(target_doc)) if target_doc else frappe.new_doc("Warehouse Transfer")
    target.transfer_type = transfer_type
    target.source_warehouse = source_warehouse
    target.target_warehouse = target_warehouse
    target.source_company = _get_warehouse_company(source_warehouse)
    target.target_company = _get_warehouse_company(target_warehouse)
    target.date_transferred = getattr(mr, "schedule_date", None) or getattr(mr, "transaction_date", None)
    target.transfer_status = "Draft"

    target.set("transfer_items", [])
    for item in get_material_request_transfer_items(source_name):
        row_source = item.get("from_warehouse") or source_warehouse
        row_target = item.get("warehouse") or target_warehouse
        if row_source != source_warehouse or row_target != target_warehouse:
            frappe.throw(
                f"Material Request {source_name} item {item.item_code} does not match the selected warehouses."
            )

        precision = frappe.get_meta("Material Request Item").get_field("ordered_qty").precision or 3
        remaining_qty = max(
            0,
            flt(item.stock_qty, precision) - flt(item.ordered_qty, precision),
        )
        if remaining_qty <= 0:
            continue

        row = target.append("transfer_items", {})
        row.item_code = item.item_code
        row.item_name = item.item_name
        row.uom = item.stock_uom
        row.issued_qty = remaining_qty
        row.received_qty = 0
        row.reference_doc = ""
        row.material_request = source_name
        row.material_request_item = item.name
    if not target.get("transfer_items"):
        frappe.throw(f"Material Request {source_name} has no transferable items.")

    return target


@frappe.whitelist()
def get_msjr_material_references(msjr_no):
    rows = []

    # Material Requests linked via msjr_reference
    mr_rows = frappe.db.sql("""
        SELECT
            'Material Request'          AS doctype,
            mr.name                     AS doc_no,
            mr.transaction_date         AS date,
            COALESCE(mr.workflow_state, mr.status, '') AS status,
            mr.owner                    AS created_by,
            COALESCE(mr.custom_remarks, '') AS purpose,
            mri.item_code,
            mri.item_name,
            mri.qty                     AS requested_qty,
            NULL                        AS issued_qty,
            mri.uom
        FROM `tabMaterial Request` mr
        JOIN `tabMaterial Request Item` mri ON mri.parent = mr.name
        WHERE mr.msjr_reference = %s
        ORDER BY mr.transaction_date, mr.name, mri.idx
    """, msjr_no, as_dict=True)
    rows.extend(mr_rows)

    # Stock Entries (Material Issue) linked via msjr_no
    se_rows = frappe.db.sql("""
        SELECT
            'Stock Entry'                        AS doctype,
            se.name                              AS doc_no,
            se.posting_date                      AS date,
            CASE se.docstatus
                WHEN 0 THEN 'Draft'
                WHEN 1 THEN 'Submitted'
                WHEN 2 THEN 'Cancelled'
                ELSE '' END                      AS status,
            COALESCE(se.custom_requestor, se.owner, '') AS created_by,
            COALESCE(se.remarks, '')             AS purpose,
            sed.item_code,
            sed.item_name,
            NULL                                 AS requested_qty,
            sed.qty                              AS issued_qty,
            sed.uom
        FROM `tabStock Entry` se
        JOIN `tabStock Entry Detail` sed ON sed.parent = se.name
        WHERE se.msjr_no = %s AND se.stock_entry_type = 'Material Issue'
        ORDER BY se.posting_date, se.name, sed.idx
    """, msjr_no, as_dict=True)
    rows.extend(se_rows)

    return rows


@frappe.whitelist()
def make_material_issuance(source_name, target_doc=None):
    from frappe.model.mapper import get_mapped_doc

    target = get_mapped_doc(
        "Machine Shop Job Request",
        source_name,
        {
            "Machine Shop Job Request": {
                "doctype": "Stock Entry",
                "field_map": {
                    "company": "company",
                },
            }
        },
        target_doc,
    )
    target.stock_entry_type = "Material Issue"
    return target


@frappe.whitelist()
def make_machine_shop_repairs_and_project(source_name, target_doc=None):
    msjr = frappe.get_doc("Machine Shop Job Request", source_name)
    if msjr.workflow_state not in ("Acknowledge", "Received"):
        frappe.throw("Project Plan can only be generated from a request in Acknowledge or Received state.")

    existing = frappe.db.exists(
        "Machine Shop Repairs and Project",
        {"msjr_no": source_name, "docstatus": ["!=", 2]}
    )
    if existing:
        frappe.throw(
            f"MSJR No <b>{source_name}</b> is already referenced in an active "
            f"Machine Shop Repairs and Project: <b>{existing}</b>."
        )

    target = frappe.get_doc(frappe.parse_json(target_doc)) if target_doc else frappe.new_doc("Machine Shop Repairs and Project")
    target.naming_series = "MSRP-.YYYY.-"
    target.msjr_no = source_name
    target.subject = msjr.work_instruction
    target.msjr_document_date = msjr.document_date
    target.date_posted = frappe.utils.today()

    return target


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_msrp_process(doctype, txt, searchfield, start, page_len, filters):
    import json as _json
    if isinstance(filters, str):
        filters = _json.loads(filters)

    parent = (filters or {}).get("parent", "") if filters else ""
    txt_like = f"%{txt or ''}%"

    return frappe.db.sql("""
        SELECT
            p.name,
            p.process_name,
            COALESCE(m.machine, '') AS machine_name
        FROM `tabMachine Shop Repairs and Project Process` p
        INNER JOIN `tabMachine Shop Repairs and Project` project ON project.name = p.parent
        LEFT JOIN `tabMachine Shop Machine` m ON m.name = p.machine
        WHERE p.parent = %(parent)s
          AND p.parenttype = 'Machine Shop Repairs and Project'
          AND project.workflow_state = 'Active'
          AND COALESCE(p.status, '') != 'Completed'
          AND COALESCE(p.plan_quantity, 0) > COALESCE(p.done_quantity, 0)
          AND (
              p.process_name LIKE %(txt)s
              OR COALESCE(m.machine, '') LIKE %(txt)s
              OR p.name LIKE %(txt)s
          )
        ORDER BY p.process_name, p.name
        LIMIT %(start)s, %(page_len)s
    """, {
        "parent": parent,
        "txt": txt_like,
        "start": int(start or 0),
        "page_len": int(page_len or 10),
    })


@frappe.whitelist()
def get_msrp_process_details(process_no):
    data = frappe.db.get_value(
        "Machine Shop Repairs and Project Process", process_no, ["process_name", "machine"], as_dict=True
    )
    return data or {}


@frappe.whitelist()
def get_process_schedule_details(process_no):
    process = frappe.db.get_value(
        "Machine Shop Repairs and Project Process",
        process_no,
        ["process_name", "machine", "duration", "plan_quantity", "done_quantity"],
        as_dict=True,
    )
    if not process:
        return {}

    duration = flt(process.get("duration") or 0)
    plan_quantity = flt(process.get("plan_quantity") or 0)
    done_quantity = flt(process.get("done_quantity") or 0)

    result = frappe.db.sql(
        """
        SELECT IFNULL(
            SUM(TIMESTAMPDIFF(SECOND, date_started, date_finished)), 0
        ) / 3600 AS consumed_hours
        FROM `tabDaily Job Report`
        WHERE process_no = %s
            AND date_started IS NOT NULL
            AND date_finished IS NOT NULL
            AND date_finished > date_started
        """,
        process_no,
        as_dict=True,
    )
    consumed_hours = flt(result[0].consumed_hours) if result else 0.0

    bal_hr = duration - consumed_hours
    bal_hr = min(bal_hr, 12.0)
    bal_hr = max(bal_hr, 0.0)

    remaining_qty = plan_quantity - done_quantity
    remaining_qty = max(remaining_qty, 0.0)

    return {
        "process_name": process.get("process_name"),
        "machine": process.get("machine"),
        "duration": duration,
        "bal_hr": bal_hr,
        "remaining_qty": remaining_qty,
    }


@frappe.whitelist()
def make_daily_job_report(process_name):
    process = frappe.get_doc("Machine Shop Repairs and Project Process", process_name)

    project_state = frappe.db.get_value(
        "Machine Shop Repairs and Project", process.parent, "workflow_state"
    )
    if project_state != "Active":
        frappe.throw(
            f"Daily Job Report can only be created when the Machine Shop Repairs and Project "
            f"<b>{process.parent}</b> is <b>Active</b>. Current status: <b>{project_state}</b>."
        )

    target = frappe.new_doc("Daily Job Report")
    target.naming_series = "DJRP-.YYYY.-.####"
    target.process_no = process_name
    target.process_title = process.process_name
    target.project_no = process.parent
    schedule_rows = frappe.db.sql(
        """
        SELECT js.parent AS schedule, js.name AS row_name, js.employee
        FROM `tabJob Schedule` js
        INNER JOIN `tabDaily Job Schedule` djs ON djs.name = js.parent
        WHERE js.process = %s AND djs.docstatus != 2
        ORDER BY djs.sched_date DESC, djs.creation DESC, js.idx ASC
        LIMIT 1
        """,
        process_name,
        as_dict=True,
    )
    if not schedule_rows:
        frappe.throw(
            f"Schedule process <b>{process.process_name}</b> in a Daily Job Schedule before creating its report."
        )
    scheduled = schedule_rows[0]
    target.daily_job_schedule = scheduled.schedule
    target.job_schedule_row = scheduled.row_name
    target.worked_by = scheduled.employee
    target.flags.ignore_permissions = True

    return target


def _get_transfer_type_for_warehouses(source_warehouse, target_warehouse):
    source_values = _get_warehouse_values(source_warehouse, ["company"])
    target_values = _get_warehouse_values(
        target_warehouse,
        ["company"],
    )
    source_company = source_values.get("company")
    target_company = target_values.get("company")
    target_is_province = _get_warehouse_is_province(target_warehouse)

    if source_company != target_company:
        return "Intercompany Warehouse Transfer"
    if target_is_province:
        return "Provincial Warehouse Transfer"
    return "Warehouse Transfer"


@frappe.whitelist()
def check_duplicate_customer_po(customer, po_no, current_name=None):
    """
    Return a list of Sales Orders for the same Customer with the same PO No.
    Excludes the current document if provided.
    """
    if not customer or not po_no:
        return []

    filters = {
        "customer": customer,
        "po_no": po_no,
        "docstatus": ["<", 2],  # exclude cancelled
    }
    if current_name:
        filters["name"] = ["!=", current_name]

    duplicates = frappe.get_all(
        "Sales Order",
        filters=filters,
        fields=["name"],
        limit=20,
        order_by="modified desc",
    )
    return [d.name for d in duplicates]
