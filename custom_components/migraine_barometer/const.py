"""Constants for the Migraine Barometer integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "migraine_barometer"

# Place (config entry) data keys. Step 1 asks only for a name; the zone is
# fixed to zone.home for now but stored so more places can be added later.
CONF_ZONE: Final = "zone"
HOME_ZONE: Final = "zone.home"
DEFAULT_PLACE_NAME: Final = "Home"

# Person (config sub-entry) data keys.
SUBENTRY_TYPE_PERSON: Final = "person"
CONF_PERSON_ENTITY: Final = "person_entity"
CONF_DEVICE_TRACKER: Final = "device_tracker"

# Version 1 entries were one entry per person with this key.
LEGACY_CONF_TRACKED_ENTITY: Final = "tracked_entity"

# Location sensor value when a tracker says "not_home" (in no zone).
LOCATION_AWAY: Final = "Away"

# Config entry option keys (setup step 2: sources; also under Configure).
CONF_PRESSURE_SENSORS: Final = "pressure_sensors"
CONF_SURFACE_PRESSURE_SENSORS: Final = "surface_pressure_sensors"
CONF_TEMPERATURE_SENSORS: Final = "temperature_sensors"
CONF_HUMIDITY_SENSORS: Final = "humidity_sensors"
CONF_GUST_SENSORS: Final = "gust_sensors"
CONF_PM25_SENSORS: Final = "pm25_sensors"
CONF_NO2_SENSORS: Final = "nitrogen_dioxide_sensors"
CONF_OZONE_SENSORS: Final = "ozone_sensors"
# Lightning: one optional sensor each, and the window (Configure).
CONF_LIGHTNING_COUNT: Final = "lightning_count_sensor"
CONF_LIGHTNING_DISTANCE: Final = "lightning_distance_sensor"
CONF_LIGHTNING_COUNT_MODE: Final = "lightning_count_mode"
CONF_LIGHTNING_WINDOW_HOURS: Final = "lightning_window_hours"
CONF_WEATHER_ENTITY: Final = "weather_entity"
CONF_USE_ONLINE: Final = "use_online"
# Travel radius (Configure only), always stored in km; see travel.py.
CONF_TRAVEL_RADIUS: Final = "travel_radius_km"

DEFAULT_OPTIONS: Final = {
    CONF_PRESSURE_SENSORS: [],
    CONF_USE_ONLINE: True,
}

# Rolling pressure-change windows, in hours.
PRESSURE_CHANGE_WINDOWS: Final = (3, 6, 12, 24, 48)
RANGE_WINDOW_HOURS: Final = 24
FORECAST_WINDOW_HOURS: Final = 24

# A person who keeps moving while travelling moves to a new rounded location at
# most this often, so travel doesn't turn into a request per kilometre.
AWAY_RELOCATE_INTERVAL: Final = timedelta(hours=1)

# How often Open-Meteo is asked for new data, and how soon to retry after
# a failed request.
OPEN_METEO_UPDATE_INTERVAL: Final = timedelta(hours=1)
OPEN_METEO_RETRY_INTERVAL: Final = timedelta(minutes=10)

# How often the pressure values are recomputed when no source changes,
# so the rolling windows keep moving forward in time.
PRESSURE_RECOMPUTE_INTERVAL: Final = timedelta(minutes=5)

# Source kinds, in fallback order.
SOURCE_SENSOR: Final = "sensor"
SOURCE_WEATHER: Final = "weather"
SOURCE_OPEN_METEO: Final = "open_meteo"

OPEN_METEO_LABEL: Final = "Open-Meteo (~1 km)"
ELEVATION_SOURCE_HA: Final = "Home Assistant setting"
ELEVATION_SOURCE_OPEN_METEO: Final = "Open-Meteo, 90 m elevation model"
OPEN_METEO_ATTRIBUTION: Final = "Weather data by Open-Meteo.com"
OPEN_METEO_AQ_LABEL: Final = "Open-Meteo air quality (CAMS)"
OPEN_METEO_AQ_ATTRIBUTION: Final = (
    "Air quality data by Open-Meteo.com, based on Copernicus Atmosphere "
    "Monitoring Service information"
)

# Open-Meteo services (one pool and request each).
SERVICE_WEATHER: Final = "weather"

# Sent (with the place's entry ID) when any of its Open-Meteo data, its
# history for the forecast card, or a person's travel status changes, so
# the card's forecast subscription can check whether to push.
SIGNAL_FORECAST_CHANGED: Final = f"{DOMAIN}_forecast_changed"

# Learning from a person's log.
CONF_LEARN: Final = "learn_from_log"
CONF_LEARN_START: Final = "learn_start_after"
CONF_LEARN_STRENGTH: Final = "learn_strength"
DEFAULT_LEARN: Final = True
DEFAULT_LEARN_START: Final = 6
LEARN_START_MIN: Final = 6
LEARN_START_MAX: Final = 50
STRENGTH_SUBTLE: Final = "subtle"
STRENGTH_MODERATE: Final = "moderate"
DEFAULT_LEARN_STRENGTH: Final = STRENGTH_SUBTLE
SERVICE_AIR_QUALITY: Final = "air_quality"
