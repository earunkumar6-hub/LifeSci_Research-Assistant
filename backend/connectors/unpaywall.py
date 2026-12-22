"""Legal open-access location lookup for known DOIs. Disabled unless UNPAYWALL_EMAIL is set."""
from backend.config import get_settings
from backend.connectors.base import get


def enabled() -> bool:
    return bool(get_settings().UNPAYWALL_EMAIL)


async def lookup(doi: str) -> dict | None:
    if not enabled() or not doi:
        return None
    try:
        data = await get(f"https://api.unpaywall.org/v2/{doi}", {"email": get_settings().UNPAYWALL_EMAIL})
    except Exception:  # noqa: BLE001
        return None
    loc = data.get("best_oa_location") or {}
    return {
        "is_oa": data.get("is_oa", False),
        "oa_status": data.get("oa_status"),
        "oa_url": loc.get("url_for_pdf") or loc.get("url"),
        "license": loc.get("license"),
    }
