"""Template context shared by every page."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from django.conf import settings
from django.urls import NoReverseMatch, reverse

log = logging.getLogger(__name__)

# (key, label, url name, group). Everyday pages first; pipeline internals below.
NAV = (
    ("overview", "Overview", "/", "Explore"),
    ("maps", "Turbulence map", "geo:maps", "Explore"),
    ("evaluation", "Model performance", "pipeline:evaluation", "Explore"),
    ("reports", "Reports", "pipeline:reports", "Explore"),
    ("pipeline_health", "Pipeline health", "core:pipeline_health", "Pipeline"),
    ("data", "Data", "pipeline:data", "Pipeline"),
    ("labels", "Labels", "pipeline:labels", "Pipeline"),
    ("training", "Training", "pipeline:training", "Pipeline"),
    ("registry", "Registry", "pipeline:registry", "Pipeline"),
    ("logs", "Logs / Jobs", "pipeline:logs", "Pipeline"),
    ("system", "System", "core:system", "Pipeline"),
    ("issues", "Known issues", "core:issues", "Pipeline"),
)


def _nav_items(path: str) -> list[dict[str, str | bool]]:
    items: list[dict[str, str | bool]] = []
    previous_group = None
    for key, label, target, group in NAV:
        try:
            url = reverse(target)
        except NoReverseMatch:  # pragma: no cover - configuration guard
            continue
        items.append({
            "key": key, "label": label, "url": url, "active": False,
            "group": group if group != previous_group else "",
        })
        previous_group = group
    # Longest matching URL wins, so /data/reports/ lights up Reports and not Data.
    matches = [i for i in items if path == i["url"] or (i["url"] != "/" and path.startswith(i["url"]))]
    if matches:
        max(matches, key=lambda i: len(i["url"]))["active"] = True
    return items


def dashboard(request):
    adapter = getattr(request, "adapter", None)
    health = []
    adapter_error = getattr(request, "adapter_error", None)
    if adapter is not None:
        try:
            health = adapter.health()
        except Exception as exc:  # never let a source break the chrome
            adapter_error = str(exc)
            log.exception("health check failed")
    statuses = {status.key: status for status in health}
    mtimes = [status.mtime for status in health if status.mtime]
    freshness = max(mtimes) if mtimes else datetime.now(timezone.utc).isoformat()
    return {
        "nav_items": _nav_items(request.path),
        "health": health,
        "health_statuses": statuses,
        "adapter": adapter,
        "adapter_error": adapter_error,
        "profile": adapter.settings.profile if adapter else None,
        "window_days": adapter.settings.window_days if adapter else None,
        "dashboard_version": settings.DASHBOARD_VERSION,
        "now_iso": datetime.now(timezone.utc).isoformat(),
        "freshness": freshness,
        "read_only": True,
    }
