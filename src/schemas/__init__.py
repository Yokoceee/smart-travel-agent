"""跨 Agent 传递的数据契约。所有模块只通过这里的模型交换数据。"""

from .attraction import Attraction
from .common import GeoPoint, PriceRange, SourceRef
from .hotel import CommuteInfo, Hotel
from .plan import (
    DayPlan,
    HardConstraints,
    PlanItem,
    TripPlan,
    VerificationIssue,
    VerificationReport,
)
from .weather import WeatherBundle, WeatherDaily, WeatherHourly

__all__ = [
    "GeoPoint",
    "PriceRange",
    "SourceRef",
    "Attraction",
    "Hotel",
    "CommuteInfo",
    "WeatherBundle",
    "WeatherDaily",
    "WeatherHourly",
    "DayPlan",
    "HardConstraints",
    "PlanItem",
    "TripPlan",
    "VerificationIssue",
    "VerificationReport",
]
