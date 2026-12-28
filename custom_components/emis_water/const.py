"""Constants for the eMIS water consumption integration."""

from datetime import timedelta

DOMAIN = "emis_water"

CONF_BASE_URL = "base_url"
DEFAULT_BASE_URL = "https://cz-sitr.suezsmartsolutions.com/eMIS.SE_VHS-Benesov"

# The portal publishes hourly data with a delay of roughly a day.
UPDATE_INTERVAL = timedelta(hours=3)

# Hours already imported are re-read this far back, so late corrections land.
REFRESH_WINDOW = timedelta(days=3)

# Upper bound for the first import; the portal keeps about 17 months.
MAX_HISTORY_MONTHS = 24

# Prices, editable in the integration's options. Defaults are the VHS Benešov
# tariff invoiced for 28.09.2026 – 26.12.2026, without VAT.
CONF_PRICE_WATER = "price_water"
CONF_PRICE_SEWAGE = "price_sewage"
CONF_FIXED_WATER = "fixed_water_per_day"
CONF_FIXED_SEWAGE = "fixed_sewage_per_day"
CONF_VAT = "vat_percent"

DEFAULT_PRICES = {
    CONF_PRICE_WATER: 61.31,  # Kč/m³
    CONF_PRICE_SEWAGE: 61.82,  # Kč/m³
    CONF_FIXED_WATER: 2.6529,  # Kč/day
    CONF_FIXED_SEWAGE: 2.7459,  # Kč/day
    CONF_VAT: 12.0,  # %
}
