import math
import json
import frappe
import requests
from frappe.auth import LoginManager
from frappe.sessions import delete_session
from frappe.utils import now_datetime
from frappe.utils import cint
from frappe.utils import today
from qcmc_logic.api.mobile_auth import (
    MobileAuthError,
    enforce_rate_limit,
    extract_mobile_token,
    issue_device_token,
    hash_mobile_token,
    revalidate_device_family,
    revoke_all_user_families,
    revoke_device_family,
    validate_device_token,
)

GEOFENCE_EXEMPT_DESIGNATIONS = {
    "account manager",
    "regional sales manager - (gma terr)",
    "regional sales manager - provincial",
    "regional sales manager - (ind/insti/sup)",
}


def _normalize_text(value):
    """Normalize text for consistent comparison: strip, lowercase, and collapse whitespace."""
    return " ".join(str(value or "").strip().lower().split())


def _is_geofence_exempt(designation):
    """Check if the given designation is exempt from geofencing."""
    return _normalize_text(designation) in GEOFENCE_EXEMPT_DESIGNATIONS


def _to_float(value, field_name):
    """Convert a value to float, throwing a user-friendly error if conversion fails."""
    try:
        return float(value)
    except Exception:
        frappe.throw(f"Invalid {field_name}")


def _haversine_m(lat1, lon1, lat2, lon2):
    """Calculate the great circle distance in meters between two points on the Earth."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _radius_from_area(area_val, area_uom):
    """Calculate an approximate radius in meters from an area value and its unit of measure."""
    if area_val in (None, ""):
        return None
    try:
        area_numeric = float(area_val)
    except Exception:
        return None

    area_uom = _normalize_text(area_uom)
    if area_uom in ("meter", "m2", "sqm", "sq meter", "square meter", "square meters"):
        area_m2 = area_numeric
    elif area_uom in ("km2", "sq km", "square kilometer", "square kilometers"):
        area_m2 = area_numeric * 1_000_000.0
    elif area_uom in ("ft2", "sq ft", "square foot", "square feet"):
        area_m2 = area_numeric * 0.09290304
    else:
        area_m2 = area_numeric

    if area_m2 <= 0:
        return None

    return math.sqrt(area_m2 / math.pi)


def _radius_from_geolocation(geojson_value):
    """Extract radius in meters from a GeoJSON string if it contains a circle or circlemarker feature."""
    if not geojson_value:
        return None

    try:
        payload = json.loads(geojson_value) if isinstance(geojson_value, str) else geojson_value
    except Exception:
        return None

    features = []
    if isinstance(payload, dict):
        if payload.get("type") == "FeatureCollection":
            features = payload.get("features") or []
        elif payload.get("type") == "Feature":
            features = [payload]

    radius_values = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        point_type = (props.get("point_type") or "").lower().strip()
        radius = props.get("radius")
        if point_type in ("circle", "circlemarker") and radius not in (None, ""):
            try:
                radius_values.append(float(radius))
            except Exception:
                continue

    if radius_values:
        return max(radius_values)

    return None


def _get_mobile_token_arg(mobile_token=None):
    return extract_mobile_token(mobile_token)


def _user_details(user_id):
    user_doc = frappe.db.get_value(
        "User", user_id, ["name", "email", "full_name"], as_dict=True
    ) or {}
    emp = frappe.db.get_value(
        "Employee",
        {"user_id": user_id},
        ["name", "employee_name", "company", "custom_location", "department", "designation"],
        as_dict=True,
    ) or {}
    designation = emp.get("designation")
    return {
        "name": user_id,
        "email": user_doc.get("email") or user_id,
        "full_name": emp.get("employee_name") or user_doc.get("full_name") or user_id,
        "employee": emp.get("name"),
        "company": emp.get("company"),
        "custom_location": emp.get("custom_location"),
        "department": emp.get("department"),
        "designation": designation,
        "geofence_exempt": _is_geofence_exempt(designation),
    }


def _mobile_auth_failure(error):
    frappe.local.response["http_status_code"] = error.http_status
    return {"success": False, "error_code": error.error_code, "message": str(error)}


def _require_secure_transport():
    request = getattr(frappe.local, "request", None)
    if not request or cint(frappe.conf.get("developer_mode")):
        return
    forwarded_proto = str(request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip()
    if not request.is_secure and forwarded_proto.lower() != "https":
        raise MobileAuthError(
            "INSECURE_TRANSPORT",
            "Mobile authentication requires HTTPS.",
            400,
        )


@frappe.whitelist(allow_guest=True)
def validate_checkin_radius(latitude=None, longitude=None, allowed_radius_meters=50):
    """Validate if the given latitude and longitude are within the allowed radius of any defined Location for the logged-in employee."""
    try:
        user = frappe.session.user
        if user == "Guest":
            frappe.throw("Not allowed", frappe.PermissionError)

        if latitude is None or longitude is None:
            return {"success": False, "allowed": False, "message": "Location is required"}

        app_lat = _to_float(latitude, "latitude")
        app_lon = _to_float(longitude, "longitude")

        emp = frappe.db.get_value(
            "Employee",
            {"user_id": user},
            ["name", "custom_location", "designation"],
            as_dict=True
        )
        if not emp:
            return {"success": False, "allowed": False, "message": "No Employee linked to this user"}

        # Bypass geofence for exempt designations
        if _is_geofence_exempt(emp.get("designation")):
            return {
                "success": True,
                "allowed": True,
                "distance_meters": 0,
                "allowed_radius_meters": 0,
                "location_name": emp.get("custom_location"),
                "message": "Geofencing bypassed for designation",
            }

        # Load all locations with coordinates
        locations = frappe.get_all(
            "Location",
            fields=[
                "name",
                "location_name",
                "latitude",
                "longitude",
                "location",
                "area",
                "area_uom",
                "custom_is_customer",
            ],
        )

        valid_locations = []
        for loc in locations:
            if loc.get("custom_is_customer"):
                continue
            if loc.get("latitude") is None or loc.get("longitude") is None:
                continue

            loc_lat = _to_float(loc.get("latitude"), "Location.latitude")
            loc_lon = _to_float(loc.get("longitude"), "Location.longitude")

            # Default radius fallback: value from app/request (50m)
            radius_m = _to_float(allowed_radius_meters, "allowed_radius_meters")

            geo_radius = _radius_from_geolocation(loc.get("location"))
            if geo_radius is not None:
                radius_m = geo_radius
            else:
                area_radius = _radius_from_area(loc.get("area"), loc.get("area_uom"))
                if area_radius is not None:
                    radius_m = area_radius
            distance_m = _haversine_m(app_lat, app_lon, loc_lat, loc_lon)
            if distance_m <= radius_m:
                valid_locations.append({
                    "name": loc.get("location_name") or loc.get("name"),
                    "distance_m": round(distance_m, 2),
                    "allowed_radius_meters": round(radius_m, 2),
                })

        if valid_locations:
            closest = sorted(valid_locations, key=lambda x: x["distance_m"])[0]
            return {
                "success": True,
                "allowed": True,
                "distance_meters": closest["distance_m"],
                "allowed_radius_meters": closest["allowed_radius_meters"],
                "location_name": closest["name"],
                "message": "Inside allowed area",
            }

        return {
            "success": True,
            "allowed": False,
            "message": "Outside allowed area",
        }

    except Exception:
        frappe.log_error(frappe.get_traceback(), "login_scan.validate_checkin_radius")
        frappe.local.response["http_status_code"] = 500
        return {"success": False, "allowed": False, "message": "Unable to validate check-in radius"}



@frappe.whitelist(allow_guest=True)
def login(username, password, device_id=None, device_name=None):
    """Authenticate user and return session details along with employee info and geofence exemption status."""
    try:
        _require_secure_transport()
        enforce_rate_limit(
            "login",
            f"{getattr(frappe.local, 'request_ip', '')}:{_normalize_text(username)}",
            limit=10,
            seconds=60 * 15,
        )
        login_manager = LoginManager()
        login_manager.authenticate(user=username, pwd=password)
        login_manager.post_login()
        frappe.db.commit()

        user_id = frappe.session.user

        user_doc = frappe.db.get_value(
            "User",
            user_id,
            ["name", "email", "full_name"],
            as_dict=True
        ) or {}

        emp = frappe.db.get_value(
            "Employee",
            {"user_id": user_id},
            ["name", "employee_name", "company", "custom_location", "department", "designation"],
            as_dict=True
        ) or {}

        designation = emp.get("designation")
        token_result = issue_device_token(
            user_id,
            employee=emp.get("name"),
            device_id=device_id,
            device_name=device_name,
        )
        frappe.db.commit()

        return {
            "success": True,
            "message": "Login successful",
            "sid": frappe.session.sid,
            "csrf_token": frappe.sessions.get_csrf_token(),
            "mobile_token": token_result.mobile_token,
            "user": {
                "name": user_id,
                "email": user_doc.get("email") or username,
                "full_name": emp.get("employee_name") or user_doc.get("full_name") or user_id,
                "employee": emp.get("name"),
                "company": emp.get("company"),
                "custom_location": emp.get("custom_location"),
                "department": emp.get("department"),
                "designation": designation,
                "geofence_exempt": _is_geofence_exempt(designation),
            }
        }

    except frappe.AuthenticationError:
        frappe.clear_messages()
        frappe.local.response["http_status_code"] = 401
        return {"success": False, "message": "Invalid username or password"}

    except MobileAuthError as error:
        return _mobile_auth_failure(error)

    except Exception:
        frappe.log_error(frappe.get_traceback(), "login_scan.login")
        frappe.local.response["http_status_code"] = 500
        return {"success": False, "message": "Login failed"}


@frappe.whitelist(allow_guest=True)
def resume_session(mobile_token=None, device_id=None, device_name=None):
    """Return fresh session details for an already authenticated user or a valid mobile token."""
    try:
        _require_secure_transport()
        mobile_token = _get_mobile_token_arg(mobile_token)
        token_result = validate_device_token(mobile_token, allow_rotation=True)
        login_manager = LoginManager()
        login_manager.login_as(token_result.user)
        new_sid = frappe.session.sid
        try:
            user = revalidate_device_family(token_result.device_session)
        except MobileAuthError:
            delete_session(new_sid)
            raise

        return {
            "success": True,
            "sid": frappe.session.sid,
            "csrf_token": frappe.sessions.get_csrf_token(),
            "user": user,
            "user_details": _user_details(user),
            "mobile_token": token_result.mobile_token,
            "token_rotated": token_result.token_rotated,
            "device_session": token_result.device_session,
        }
    except MobileAuthError as error:
        if error.error_code in {
            "MOBILE_TOKEN_MISSING",
            "MOBILE_TOKEN_INVALID",
            "MOBILE_TOKEN_REVOKED",
            "MOBILE_TOKEN_EXPIRED",
        }:
            try:
                enforce_rate_limit(
                    "resume-invalid",
                    str(getattr(frappe.local, "request_ip", "") or "unknown"),
                    limit=10,
                    seconds=60 * 15,
                )
            except MobileAuthError as rate_error:
                return _mobile_auth_failure(rate_error)
        return _mobile_auth_failure(error)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "login_scan.resume_session")
        frappe.local.response["http_status_code"] = 503
        return {
            "success": False,
            "error_code": "AUTH_TEMPORARILY_UNAVAILABLE",
            "message": "Authentication service is temporarily unavailable.",
        }


@frappe.whitelist(allow_guest=True)
def logout(mobile_token=None):
    """Revoke the current device family and invalidate the current SID."""
    try:
        _require_secure_transport()
    except MobileAuthError as error:
        return _mobile_auth_failure(error)

    token = _get_mobile_token_arg(mobile_token)
    if token:
        device_session = frappe.db.get_value(
            "Mobile Device Token",
            {"token_hash": hash_mobile_token(token)},
            "device_session",
        )
        if device_session:
            revoke_device_family(
                device_session,
                actor=frappe.session.user if frappe.session.user != "Guest" else None,
                reason="User logout",
            )

    sid = str(getattr(frappe.session, "sid", "") or "")
    if sid and sid != "Guest":
        delete_session(sid)
    return {"success": True, "message": "Logged out"}


@frappe.whitelist()
def revoke_device_session(device_session, reason=None):
    frappe.only_for("System Manager")
    revoked = revoke_device_family(
        device_session,
        actor=frappe.session.user,
        reason=reason or "Administrator revoked device session",
    )
    return {"success": True, "device_session": device_session, "revoked": bool(revoked)}


@frappe.whitelist()
def revoke_all_mobile_sessions(user, reason=None):
    frappe.only_for("System Manager")
    count = revoke_all_user_families(
        user,
        actor=frappe.session.user,
        reason=reason or "Administrator revoked all mobile sessions",
    )
    return {"success": True, "user": user, "revoked_device_sessions": count}


@frappe.whitelist(allow_guest=True)
def create_employee_checkin(
    log_type="IN",
    latitude=None,
    longitude=None,
    device_id=None,
    custom_customer=None,
    custom_activities=None,
    skip_auto_attendance=0,
    allowed_radius_meters=50
):
    """Create an Employee Checkin record for the logged-in user, validating geofence if applicable."""
    user = frappe.session.user
    if user == "Guest":
        frappe.throw("Not allowed", frappe.PermissionError)

    log_type = (log_type or "IN").upper()
    if log_type not in ("IN", "OUT"):
        frappe.throw("Invalid log_type. Use IN or OUT.")

    employee = frappe.db.get_value(
        "Employee",
        {"user_id": user},
        ["name", "custom_location", "designation"],
        as_dict=True
    )
    if not employee:
        frappe.throw("No Employee linked to this user")

    is_exempt = _is_geofence_exempt(employee.get("designation"))

    matched_location = None
    custom_address = None

    if not is_exempt:
        if latitude is None or longitude is None:
            frappe.throw("Location is required for check in/check out")

        app_lat = _to_float(latitude, "latitude")
        app_lon = _to_float(longitude, "longitude")
        radius_m = _to_float(allowed_radius_meters, "allowed_radius_meters")

        locations = frappe.get_all(
            "Location",
            fields=["name", "latitude", "longitude", "location", "area", "area_uom", "custom_is_customer"],
        )

        nearest = None

        for loc in locations:
            if loc.get("custom_is_customer"):
                continue
            if loc.get("latitude") is None or loc.get("longitude") is None:
                continue

            loc_lat = _to_float(loc.get("latitude"), "Location.latitude")
            loc_lon = _to_float(loc.get("longitude"), "Location.longitude")

            # Default radius fallback: value from app/request (50m)
            radius_m = _to_float(allowed_radius_meters, "allowed_radius_meters")

            geo_radius = _radius_from_geolocation(loc.get("location"))
            if geo_radius is not None:
                radius_m = geo_radius
            else:
                area_radius = _radius_from_area(loc.get("area"), loc.get("area_uom"))
                if area_radius is not None:
                    radius_m = area_radius
            distance_m = _haversine_m(app_lat, app_lon, loc_lat, loc_lon)
            if distance_m <= radius_m:
                if nearest is None or distance_m < nearest["distance_m"]:
                    nearest = {
                        "name": loc.get("name"),  # docname (GUYONG, EDSA, etc.)
                        "distance_m": distance_m,
                        "radius_m": radius_m,
                    }

        if not nearest:
            frappe.throw("Outside allowed area.")

        matched_location = nearest["name"]
        distance_m = nearest["distance_m"]
        radius_m = nearest["radius_m"]

        # Reverse-geocode address
        try:
            addr_res = reverse_geocode(app_lat, app_lon, 18)
            if addr_res and addr_res.get("success"):
                custom_address = addr_res.get("display_name")
        except Exception:
            custom_address = None
    else:
        app_lat = _to_float(latitude, "latitude") if latitude is not None else None
        app_lon = _to_float(longitude, "longitude") if longitude is not None else None
        radius_m = 0
        distance_m = 0

        # Optional: still resolve address for exempt users
        try:
            if app_lat is not None and app_lon is not None:
                addr_res = reverse_geocode(app_lat, app_lon, 18)
                if addr_res and addr_res.get("success"):
                    custom_address = addr_res.get("display_name")
        except Exception:
            custom_address = None

    doc = frappe.new_doc("Employee Checkin")
    doc.employee = employee.get("name")
    doc.log_type = log_type
    doc.time = now_datetime()
    doc.device_id = device_id
    doc.skip_auto_attendance = int(skip_auto_attendance)

    valid_columns = doc.meta.get_valid_columns()
    if "latitude" in valid_columns and app_lat is not None:
        doc.latitude = app_lat
    if "longitude" in valid_columns and app_lon is not None:
        doc.longitude = app_lon
    if "custom_location_name" in valid_columns and matched_location:
        doc.custom_location_name = matched_location
    if "custom_address" in valid_columns and custom_address:
        doc.custom_address = custom_address
    if "custom_customer" in valid_columns and custom_customer:
        doc.custom_customer = custom_customer
    if "custom_activities" in valid_columns and custom_activities:
        doc.custom_activities = custom_activities

    doc.insert()
    frappe.db.commit()

    return {
        "success": True,
        "checkin": doc.name,
        "employee": employee.get("name"),
        "time": doc.time,
        "latitude": app_lat,
        "longitude": app_lon,
        "custom_location_name": matched_location,
        "custom_address": custom_address,
        "distance_meters": round(distance_m, 2),
        "allowed_radius_meters": radius_m,
        "geofence_exempt": is_exempt,
    }





@frappe.whitelist(allow_guest=True)
def get_checkin_history(employee=None, limit=100):
    """Fetch recent check-in history for the logged-in employee, with optional employee filter and limit."""
    try:
        if frappe.session.user == "Guest":
            frappe.local.response["http_status_code"] = 401
            return {"success": False, "message": "Not authenticated"}

        if not employee:
            employee = frappe.db.get_value(
                "Employee",
                {"user_id": frappe.session.user},
                "name"
            )

        if not employee:
            return {"success": True, "checkins": []}

        employee_designation = frappe.db.get_value("Employee", employee, "designation")
        apply_today_only_filter = _is_geofence_exempt(employee_designation)

        try:
            limit = int(limit)
        except Exception:
            limit = 100
        limit = max(1, min(limit, 500))

        filters = {"employee": employee}
        if apply_today_only_filter:
            current_day = today()
            filters["time"] = ["between", [f"{current_day} 00:00:00", f"{current_day} 23:59:59"]]

        rows = frappe.get_all(
            "Employee Checkin",
            filters=filters,
            fields=["name", "employee", "log_type", "time", "creation",
                    "latitude", "longitude", "custom_location_name", "custom_activities"],
            order_by="time desc",
            limit_page_length=limit,
        )

        checkins = []
        for row in rows:
            checkins.append({
                "name": row.get("name"),
                "employee": row.get("employee"),
                "log_type": row.get("log_type"),
                "time": row.get("time") or row.get("creation"),
                "latitude": row.get("latitude"),
                "longitude": row.get("longitude"),
                "custom_location_name": row.get("custom_location_name"),
                "custom_activities": row.get("custom_activities"),
            })

        return {"success": True, "checkins": checkins}

    except Exception:
        frappe.log_error(frappe.get_traceback(), "login_scan.get_checkin_history")
        frappe.local.response["http_status_code"] = 500
        return {"success": False, "message": "Unable to load check-in history"}


    





@frappe.whitelist()
def reverse_geocode(latitude=None, longitude=None, zoom=18):
    """Reverse geocode latitude and longitude to a human-readable address using OpenStreetMap's Nominatim API."""
    if latitude is None or longitude is None:
        return {"success": False, "message": "Latitude and longitude are required"}

    try:
        lat = float(latitude)
        lon = float(longitude)
    except Exception:
        return {"success": False, "message": "Invalid latitude/longitude"}

    zoom = cint(zoom) or 18
    zoom = max(5, min(zoom, 20))

    url = "https://nominatim.openstreetmap.org/reverse"
    params = {
        "format": "jsonv2",
        "lat": f"{lat:.6f}",
        "lon": f"{lon:.6f}",
        "zoom": zoom,
        "addressdetails": 1,
    }
    headers = {
        "Accept": "application/json",
        "User-Agent": "GeoTime-QCMC/1.0 (support@yourdomain.com)",
        "Accept-Language": "en",
    }

    try:
        res = requests.get(url, params=params, headers=headers, timeout=8)
        res.raise_for_status()
        data = res.json()
        display_name = (data.get("display_name") or "").strip()

        return {
            "success": True,
            "display_name": display_name,
            "address": data.get("address") or {},
            "lat": data.get("lat"),
            "lon": data.get("lon"),
        }
    except Exception:
        frappe.log_error(frappe.get_traceback(), "login_scan.reverse_geocode")
        frappe.local.response["http_status_code"] = 500
        return {"success": False, "message": "Unable to reverse geocode"}


@frappe.whitelist(allow_guest=True)
def update_checkin_activities(checkin_id=None, custom_activities=None):
    """Update custom_activities field for an Employee Checkin record."""
    try:
        if frappe.session.user == "Guest":
            frappe.local.response["http_status_code"] = 401
            return {"success": False, "message": "Not authenticated"}

        if not checkin_id:
            return {"success": False, "message": "Checkin ID is required"}

        # Verify the checkin belongs to the current user's employee record
        employee = frappe.db.get_value(
            "Employee",
            {"user_id": frappe.session.user},
            "name",
            as_dict=True
        )
        if not employee:
            return {"success": False, "message": "No Employee linked to this user"}

        # Check if the checkin exists and belongs to this employee
        checkin = frappe.db.get_value(
            "Employee Checkin",
            {"name": checkin_id, "employee": employee.name},
            "name",
            as_dict=True
        )
        if not checkin:
            return {"success": False, "message": "Checkin not found or access denied"}

        # Update the custom_activities field
        frappe.db.set_value("Employee Checkin", checkin_id, "custom_activities", custom_activities)
        frappe.db.commit()

        return {
            "success": True,
            "message": "Activities updated successfully",
            "checkin_id": checkin_id,
            "custom_activities": custom_activities,
        }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "login_scan.update_checkin_activities")
        frappe.local.response["http_status_code"] = 500
        return {"success": False, "message": f"Unable to update activities: {str(e)}"}
