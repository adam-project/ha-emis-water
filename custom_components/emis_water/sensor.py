"""Sensors: data freshness, consumption per period and what it costs.

The hourly history itself is written to long-term statistics by the
coordinator (the portal lags by more than a day, so there is no "today").
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import EmisConfigEntry
from .const import DOMAIN
from .coordinator import EmisCoordinator, EmisData, Period

CURRENCY = "Kč"


@dataclass(frozen=True, kw_only=True)
class EmisSensorDescription(SensorEntityDescription):
    """Sensor description with its value getter."""

    value_fn: Callable[[EmisData], Any]
    attrs_fn: Callable[[EmisData], dict[str, Any]] | None = None


def _last_data(data: EmisData) -> datetime | None:
    if data.last_hour is None:
        return None
    return data.last_hour.replace(tzinfo=dt_util.get_default_time_zone())


def _cost(period_fn: Callable[[EmisData], Period | None]) -> Callable[[EmisData], Any]:
    def value(data: EmisData) -> float | None:
        period = period_fn(data)
        if period is None:
            return None
        return round(data.prices.cost(period.litres, period.days), 0)

    return value


def _m3(period_fn: Callable[[EmisData], Period]) -> Callable[[EmisData], Any]:
    return lambda data: round(period_fn(data).litres / 1000, 3)


SENSORS: tuple[EmisSensorDescription, ...] = (
    EmisSensorDescription(
        key="last_data",
        translation_key="last_data",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_last_data,
    ),
    EmisSensorDescription(
        key="last_day",
        translation_key="last_day",
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=0,
        icon="mdi:water",
        value_fn=lambda data: (
            data.last_day_period.litres if data.last_day_period else None
        ),
        attrs_fn=lambda data: {"day": data.last_day},
    ),
    EmisSensorDescription(
        key="month",
        translation_key="month",
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=2,
        icon="mdi:water",
        value_fn=_m3(lambda data: data.month),
        attrs_fn=lambda data: {"days_with_data": data.month.days},
    ),
    EmisSensorDescription(
        key="previous_month",
        translation_key="previous_month",
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=2,
        icon="mdi:water",
        value_fn=_m3(lambda data: data.previous_month),
    ),
    EmisSensorDescription(
        key="last_day_cost",
        translation_key="last_day_cost",
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=0,
        icon="mdi:cash",
        value_fn=_cost(lambda data: data.last_day_period),
        attrs_fn=lambda data: {"day": data.last_day},
    ),
    EmisSensorDescription(
        key="month_cost",
        translation_key="month_cost",
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=0,
        icon="mdi:cash",
        value_fn=_cost(lambda data: data.month),
    ),
    EmisSensorDescription(
        key="previous_month_cost",
        translation_key="previous_month_cost",
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=0,
        icon="mdi:cash",
        value_fn=_cost(lambda data: data.previous_month),
    ),
    EmisSensorDescription(
        key="price",
        translation_key="price",
        native_unit_of_measurement=f"{CURRENCY}/m³",
        suggested_display_precision=2,
        icon="mdi:cash",
        value_fn=lambda data: round(data.prices.per_m3, 2),
        attrs_fn=lambda data: {
            "water_per_m3": round(data.prices.water_m3, 2),
            "sewage_per_m3": round(data.prices.sewage_m3, 2),
            "fixed_per_day": round(data.prices.fixed_day, 4),
            "vat_included": True,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EmisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        EmisSensor(coordinator, entry, description) for description in SENSORS
    )


class EmisSensor(CoordinatorEntity[EmisCoordinator], SensorEntity):
    """A value derived from the portal data."""

    entity_description: EmisSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: EmisCoordinator,
        entry: EmisConfigEntry,
        description: EmisSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Voda",
            manufacturer="SUEZ eMIS",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, when the sensor has any."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
