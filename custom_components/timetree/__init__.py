"""The TimeTree integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .api import TimeTreeApi
from .const import CONFIGURATION_URL, DOMAIN, MANUFACTURER
from .coordinator import TimeTreeCoordinator
from .entity import hub_identifier
from .export import ExportManager
from .options import TimeTreeOptions
from .services import async_register_services, async_remove_services
from .store import TimeTreeSyncStore

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.CALENDAR, Platform.SENSOR]


@dataclass
class TimeTreeRuntimeData:
    """Runtime objects of a TimeTree config entry."""

    api: TimeTreeApi
    coordinator: TimeTreeCoordinator
    store: TimeTreeSyncStore
    exporter: ExportManager
    hub_device_id: str | None = None


def _pop_pending_session(
    hass: HomeAssistant, email: str
) -> tuple[str | None, str | None] | None:
    """Return and clear a session validated during the config/reauth flow."""
    domain_data = hass.data.get(DOMAIN)
    if not isinstance(domain_data, dict):
        return None
    pending = domain_data.get("pending_sessions")
    if not isinstance(pending, dict):
        return None
    return pending.pop(email.strip().lower(), None)


def _resolve_session(
    store: TimeTreeSyncStore,
    entry: ConfigEntry,
    pending: tuple[str | None, str | None] | None,
) -> tuple[str | None, str | None]:
    """Return the session to use for ``entry`` and persist it in ``store``."""
    email = entry.data[CONF_EMAIL]
    if pending is not None:
        device_uuid, session_id = pending
        store.set_session(email, device_uuid, session_id)
        return device_uuid, session_id
    device_uuid, session_id = store.get_session(email)
    if device_uuid is None and session_id is None:
        # Version 2.1.1 kept the device uuid in the config entry and the session
        # id under "auth" in the store. Carry both over once.
        legacy_uuid = entry.data.get("device_uuid")
        if isinstance(legacy_uuid, str) and legacy_uuid:
            device_uuid = legacy_uuid
            session_id = store.legacy_session_id
            store.set_session(email, device_uuid, session_id)
            store.async_save()
    return device_uuid, session_id


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up TimeTree from a config entry."""
    options = TimeTreeOptions.from_entry(entry)
    email = entry.data[CONF_EMAIL]

    store = TimeTreeSyncStore(hass, entry.entry_id)
    await store.async_load()

    pending = _pop_pending_session(hass, email)
    device_uuid, session_id = _resolve_session(store, entry, pending)

    def _persist_session(new_device_uuid: str, new_session_id: str | None) -> None:
        def _apply() -> None:
            store.set_session(email, new_device_uuid, new_session_id)
            store.async_save()

        loop = getattr(hass, "loop", None)
        if loop is not None and hasattr(loop, "call_soon_threadsafe"):
            loop.call_soon_threadsafe(_apply)
        else:
            _apply()

    api = await TimeTreeApi.async_create(
        hass,
        email,
        entry.data[CONF_PASSWORD],
        device_uuid=device_uuid,
        session_id=session_id,
        on_session_update=_persist_session,
    )
    coordinator = TimeTreeCoordinator(hass, entry, api, options)
    await coordinator.async_config_entry_first_refresh()

    if (
        (device_uuid, session_id) != (api.device_uuid, api.session_id)
        or pending is not None
    ):
        store.set_session(email, api.device_uuid, api.session_id)
        await store.async_save_now()

    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={hub_identifier(entry.entry_id)},
        name=f"TimeTree {entry.title}",
        manufacturer=MANUFACTURER,
        model="TimeTree account",
        entry_type=dr.DeviceEntryType.SERVICE,
        configuration_url=CONFIGURATION_URL,
    )

    exporter = ExportManager(hass, entry, coordinator, store)
    entry.runtime_data = TimeTreeRuntimeData(
        api=api,
        coordinator=coordinator,
        store=store,
        exporter=exporter,
        hub_device_id=device.id,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_register_services(hass)
    exporter.async_start()

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a TimeTree config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False

    runtime: TimeTreeRuntimeData = entry.runtime_data
    runtime.exporter.async_stop()
    await runtime.store.async_save_now()
    await runtime.api.async_close()
    async_remove_services(hass, entry.entry_id)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate an old (single calendar) config entry."""
    if entry.version > 1:
        return False
    # ``TimeTreeOptions.from_entry`` understands the 1.x layout, so the entry
    # only has to be re-versioned and reloaded.
    hass.config_entries.async_update_entry(entry, version=1, minor_version=1)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
