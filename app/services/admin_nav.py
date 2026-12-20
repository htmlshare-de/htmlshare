"""Gliederung des Admin-Bereichs: Menü und Startseite ``/admin``.

Eine Stelle für beide, damit Menü und Kacheln nicht auseinanderlaufen. Was ein
Konto sieht, hängt nur an seinen Rechten (ADR 0009) und an zwei Schaltern der
Instanz; Rechte prüft weiter jede Seite selbst. Ein Abschnitt ohne sichtbaren
Eintrag fällt weg.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    href: str
    icon: str
    # Zähler am Eintrag: ``reports`` (offene Meldungen) oder ``limits``
    # (erreichte Zugriffsgrenzen, per JavaScript nachgeladen).
    badge: str | None = None


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    icon: str
    entries: list[Entry] = field(default_factory=list)


def sections(
    perms: set[str] | frozenset[str],
    *,
    groups_on: bool,
    instance_wide: bool,
    updates_on: bool,
) -> list[Section]:
    """Sichtbare Abschnitte mit ihren Einträgen, in der Reihenfolge des Menüs.

    ``instance_wide``: das Konto ist nicht an eine Gruppe gebunden (ohne
    Gruppen immer wahr). ``updates_on``: Updates aus dem Admin-Bereich sind an.
    """
    can = perms.__contains__
    partner_full = can("system.partner_apps")
    partner_links_only = can("admin.partner_links") and not partner_full

    people = [
        Entry("users", "Benutzer", "/admin/users", "bi-people"),
        Entry("invites", "Einladungscodes", "/admin/einladungen", "bi-qr-code"),
        Entry("permissions", "Berechtigungen", "/admin/permissions", "bi-shield-check"),
        Entry("partner_links", "Partner-Apps", "/admin/partner", "bi-plug"),
    ]
    people_on = {
        "users": can("admin.users"),
        "invites": can("admin.signup_codes"),
        "permissions": can("admin.permissions") or can("system.permissions"),
        "partner_links": partner_links_only,
    }

    group = []
    if can("system.groups"):
        group.append(Entry("groups", "Gruppen", "/admin/gruppen", "bi-collection"))
    elif groups_on and can("admin.group_settings"):
        group.append(Entry("my_group", "Meine Gruppe", "/admin/gruppen", "bi-collection"))

    watch = [
        Entry("reports", "Meldungen", "/admin/meldungen", "bi-flag", badge="reports"),
        Entry("statistics", "Statistik", "/admin/statistik", "bi-bar-chart-line"),
        Entry("audit", "Audit-Log", "/admin/audit", "bi-list-check"),
    ]
    watch_on = {
        "reports": can("admin.reports"),
        "statistics": can("admin.statistics"),
        "audit": can("admin.audit"),
    }

    messages = [
        Entry("messages", "Banner und Mails", "/admin/mitteilungen", "bi-megaphone"),
        Entry("terms", "Nutzungsbedingungen", "/admin/nutzungsbedingungen", "bi-file-earmark-text"),
    ]
    messages_on = {
        "messages": can("admin.communication"),
        "terms": can("admin.communication") and instance_wide,
    }

    instance = [
        Entry("settings", "Einstellungen", "/admin/settings", "bi-sliders",
              badge="limits" if can("system.settings") else None),
        Entry("updates", "Updates und Wartung", "/admin/updates", "bi-tools"),
        Entry("partner", "Partner-Apps", "/admin/partner", "bi-plug"),
    ]
    instance_on = {
        "settings": can("admin.settings") or can("system.settings"),
        "updates": updates_page_visible(perms, updates_on=updates_on),
        "partner": partner_full,
    }

    out = [
        Section("people", "Personen", "bi-people", [e for e in people if people_on[e.key]]),
        Section("group", "Gruppe", "bi-collection", group),
        Section("watch", "Aufsicht", "bi-eye", [e for e in watch if watch_on[e.key]]),
        Section("messages", "Mitteilungen", "bi-megaphone", [e for e in messages if messages_on[e.key]]),
        Section("instance", "Instanz", "bi-hdd-network", [e for e in instance if instance_on[e.key]]),
    ]
    return [s for s in out if s.entries]


def updates_page_visible(perms: set[str] | frozenset[str], *, updates_on: bool) -> bool:
    """Sieht das Konto auf ``/admin/updates`` mindestens eine Karte?"""
    return (
        (updates_on and "system.updates" in perms)
        or "system.maintenance" in perms
        or "system.settings" in perms
    )
