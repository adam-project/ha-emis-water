"""Coordinator: reads the portal and writes hourly long-term statistics."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging

import aiohttp

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.unit_conversion import VolumeConverter

from .api import EmisAuthError, EmisClient, EmisError, Reading
from .const import (
    CONF_FIXED_SEWAGE,
    CONF_FIXED_WATER,
    CONF_PRICE_SEWAGE,
    CONF_PRICE_WATER,
    CONF_VAT,
    DEFAULT_PRICES,
    DOMAIN,
    MAX_HISTORY_MONTHS,
    REFRESH_WINDOW,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

CURRENCY = "CZK"


@dataclass(frozen=True, slots=True)
class Prices:
    """Tariff with VAT included."""

    water_m3: float
    sewage_m3: float
    fixed_day: float

    @property
    def per_m3(self) -> float:
        """Return the price of one cubic metre, water plus sewage."""
        return self.water_m3 + self.sewage_m3

    def cost(self, litres: float, days: int) -> float:
        """Return the cost of `litres` consumed over `days` days."""
        return litres / 1000 * self.per_m3 + days * self.fixed_day

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> Prices:
        """Read the tariff from the entry options."""
        opt = {**DEFAULT_PRICES, **entry.options}
        vat = 1 + opt[CONF_VAT] / 100
        return cls(
            water_m3=opt[CONF_PRICE_WATER] * vat,
            sewage_m3=opt[CONF_PRICE_SEWAGE] * vat,
            fixed_day=(opt[CONF_FIXED_WATER] + opt[CONF_FIXED_SEWAGE]) * vat,
        )


@dataclass(frozen=True, slots=True)
class Period:
    """Consumption over a period and the number of days it is billed for."""

    litres: float
    days: int


@dataclass(frozen=True, slots=True)
class EmisData:
    """What the sensors show."""

    prices: Prices
    last_hour: datetime | None
    last_day: date | None
    last_day_period: Period | None
    month: Period
    previous_month: Period


def _previous_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


class EmisCoordinator(DataUpdateCoordinator[EmisData]):
    """Fetches readings and imports them as external statistics."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: EmisClient
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._client = client
        account = slugify(entry.data[CONF_USERNAME])
        self.statistic_id = f"{DOMAIN}:consumption_{account}"
        self.cost_statistic_id = f"{DOMAIN}:cost_{account}"

    async def _async_update_data(self) -> EmisData:
        try:
            return await self._import()
        except EmisAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (EmisError, aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Portal could not be read: {err}") from err

    def _to_utc(self, readings: list[Reading]) -> dict[datetime, float]:
        """Map readings to UTC hour starts; a repeated hour is the DST fold."""
        tz = dt_util.get_default_time_zone()
        seen: set[datetime] = set()
        hourly: dict[datetime, float] = {}
        for reading in readings:
            naive = reading.start.replace(minute=0, second=0, microsecond=0)
            fold = 1 if naive in seen else 0
            seen.add(naive)
            start = dt_util.as_utc(naive.replace(tzinfo=tz, fold=fold))
            hourly[start] = hourly.get(start, 0.0) + reading.litres
        return hourly

    async def _fetch_since(self, since: datetime | None) -> list[Reading]:
        """Fetch whole months back to `since`, or all history when None.

        The previous month is always included; the monthly sensors need it.
        """
        now = dt_util.now()
        year, month = now.year, now.month
        oldest_needed = _previous_month(year, month)
        if since is not None:
            local_since = dt_util.as_local(since)
            oldest_needed = min(oldest_needed, (local_since.year, local_since.month))
        readings: list[Reading] = []
        for index in range(MAX_HISTORY_MONTHS):
            month_readings = await self._client.fetch_month(year, month)
            readings.extend(month_readings)
            if since is not None:
                if (year, month) <= oldest_needed:
                    break
            elif index > 0 and not month_readings:
                # The current month may legitimately be empty on its first days.
                break
            year, month = _previous_month(year, month)
        readings.sort(key=lambda reading: reading.start)
        return readings

    async def _last_stat(self, statistic_id: str) -> dict | None:
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, statistic_id, True, {"sum"}
        )
        return (last.get(statistic_id) or [None])[0]

    async def _sum_before(
        self, statistic_id: str, first: datetime, last_stat: dict | None
    ) -> float:
        """Return the running total recorded just before the hour `first`."""
        if last_stat is None:
            return 0.0
        if last_stat["start"] < first.timestamp():
            return last_stat.get("sum") or 0.0
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            first - timedelta(days=62),
            first,
            {statistic_id},
            "hour",
            None,
            {"sum"},
        )
        earlier = rows.get(statistic_id) or []
        return (earlier[-1].get("sum") or 0.0) if earlier else 0.0

    async def _write(
        self,
        metadata: StatisticMetaData,
        hourly: dict[datetime, float],
        last_stat: dict | None,
    ) -> None:
        """Write the hours from the refresh window on, continuing the total."""
        starts = sorted(hourly)
        if last_stat is not None:
            since = dt_util.utc_from_timestamp(last_stat["start"]) - REFRESH_WINDOW
            starts = [start for start in starts if start >= since]
        if not starts:
            return
        total = await self._sum_before(metadata["statistic_id"], starts[0], last_stat)
        statistics: list[StatisticData] = []
        for start in starts:
            total += hourly[start]
            statistics.append(StatisticData(start=start, state=hourly[start], sum=total))
        async_add_external_statistics(self.hass, metadata, statistics)
        _LOGGER.debug(
            "Imported %s hourly values into %s from %s",
            len(statistics),
            metadata["statistic_id"],
            starts[0],
        )

    async def _import(self) -> EmisData:
        prices = Prices.from_entry(self.config_entry)
        last_stat = await self._last_stat(self.statistic_id)
        last_cost_stat = await self._last_stat(self.cost_statistic_id)

        since: datetime | None = None
        if last_stat is not None:
            since = dt_util.utc_from_timestamp(last_stat["start"]) - REFRESH_WINDOW

        readings = await self._fetch_since(since)
        hourly = self._to_utc(readings)
        title = self.config_entry.title

        await self._write(
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Spotřeba vody ({title})",
                source=DOMAIN,
                statistic_id=self.statistic_id,
                unit_class=VolumeConverter.UNIT_CLASS,
                unit_of_measurement=UnitOfVolume.LITERS,
            ),
            hourly,
            last_stat,
        )
        # Consumption-based part only (water + sewage, with VAT); the fixed
        # daily charge has no place in an hourly cost series.
        await self._write(
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Cena vody ({title})",
                source=DOMAIN,
                statistic_id=self.cost_statistic_id,
                unit_class=None,
                unit_of_measurement=CURRENCY,
            ),
            {start: litres / 1000 * prices.per_m3 for start, litres in hourly.items()},
            last_cost_stat,
        )

        return self._summarise(readings, prices, dt_util.now().date())

    @staticmethod
    def _summarise(readings: list[Reading], prices: Prices, today: date) -> EmisData:
        this_month = (today.year, today.month)
        prev_month = _previous_month(*this_month)
        per_day: dict[date, list[float]] = {}
        for reading in readings:
            per_day.setdefault(reading.start.date(), []).append(reading.litres)

        def month_total(key: tuple[int, int]) -> tuple[float, date | None]:
            days = [day for day in per_day if (day.year, day.month) == key]
            return sum(sum(per_day[day]) for day in days), max(days, default=None)

        month_litres, month_last = month_total(this_month)
        prev_litres, prev_last = month_total(prev_month)
        month = Period(month_litres, month_last.day if month_last else 0)
        previous = Period(prev_litres, monthrange(*prev_month)[1] if prev_last else 0)

        # The newest day is usually incomplete; report the latest full one.
        full_days = [day for day, values in per_day.items() if len(values) >= 23]
        last_day = max(full_days, default=None)
        return EmisData(
            prices=prices,
            last_hour=readings[-1].start if readings else None,
            last_day=last_day,
            last_day_period=Period(sum(per_day[last_day]), 1) if last_day else None,
            month=month,
            previous_month=previous,
        )
