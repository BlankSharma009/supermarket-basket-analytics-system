"""Data-driven business recommendations (an "action plan") from the analytics.

Each rule reads one area of the data (basket size, demand trend, item
forecasts, associations, weekdays, seasonality, repeat purchases, range) and,
when the evidence supports it, returns an ``Insight``: what to do, why, and
the numbers behind it. Thresholds are deliberately conservative, and rules
say so when the evidence is weak (for example when item pairs barely beat
chance) rather than recommending something the data does not support.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from basket_analytics.exceptions import ValidationError
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.services.analytics import BasketAnalytics
from basket_analytics.services.forecasting import ForecastService

Priority = Literal["High", "Medium", "Low"]
_ORDER = {"High": 0, "Medium": 1, "Low": 2}
MIN_ACCURACY = 80.0  # item forecasts less accurate than this are not acted on


@dataclass(frozen=True)
class Insight:
    area: str  # e.g. "Basket growth", "Inventory", "Cross-sell"
    priority: Priority
    title: str
    action: str
    evidence: str
    metric: str = ""  # one headline figure for the card


def _names(values: list[str], limit: int = 4) -> str:
    values = values[:limit]
    return ", ".join(values[:-1]) + f" and {values[-1]}" if len(values) > 1 else "".join(values)


class InsightService:
    def __init__(
        self, analytics: BasketAnalytics, forecasts: ForecastService, activity: ActivityLogger
    ) -> None:
        self.analytics = analytics
        self.forecasts = forecasts
        self.activity = activity

    def action_plan(self) -> list[Insight]:
        summary = self.analytics.summary()
        if not summary.get("basket_count"):
            return []
        rules = [
            self._demand_trend,
            self._basket_size,
            self._rising_items,
            self._falling_items,
            self._anchor_items,
            self._cross_sell,
            self._weekdays,
            self._seasonality,
            self._loyalty,
            self._range_review,
        ]
        insights: list[Insight] = []
        for rule in rules:
            try:
                found = rule()
            except ValidationError:  # not enough data for this rule
                continue
            if found:
                insights.append(found)
        insights.sort(key=lambda i: _ORDER[i.priority])
        self.activity.record("action_plan", insights=len(insights))
        return insights

    # -- rules --------------------------------------------------------------------------

    def _demand_trend(self) -> Insight | None:
        result = self.forecasts.forecast("month", 3)
        yoy, change = result.stats["yoy_pct"], result.stats["change_pct"]
        evidence = (
            f"Last 3 months: {result.stats['recent_total']:,.0f} baskets "
            f"({yoy:+.1f}% on the same months a year earlier). Forecast for the next 3 "
            f"months: {result.stats['forecast_total']:,.0f} ({change:+.1f}%), "
            f"{result.model.lower()} model, {result.stats['accuracy_pct']:.0f}% backtest accuracy."
        )
        if yoy < -5 or change < -5:
            return Insight(
                "Demand",
                "High",
                "Basket volume is declining",
                "Launch a win-back campaign for lapsed members and review pricing on "
                "the top traffic-driving items before the decline compounds.",
                evidence,
                f"{yoy:+.1f}% YoY",
            )
        if yoy > 5 or change > 5:
            return Insight(
                "Demand",
                "Medium",
                "Basket volume is growing",
                "Raise baseline orders and staffing in line with the forecast and watch "
                "availability on the top items.",
                evidence,
                f"{yoy:+.1f}% YoY",
            )
        return Insight(
            "Demand",
            "Low",
            "Basket volume is steady",
            "Keep current ordering levels.",
            evidence,
            f"{yoy:+.1f}% YoY",
        )

    def _basket_size(self) -> Insight | None:
        sizes = self.analytics.basket_size_distribution()
        stats = self.analytics.basket_size_stats()
        total = sizes["basket_count"].sum()
        small = sizes.loc[sizes["basket_size"] <= 2, "basket_count"].sum()
        share = small / total * 100
        if share < 40:
            return None
        mean = stats["mean_size"]
        uplift = 0.25 * total
        return Insight(
            "Basket growth",
            "High" if share >= 60 else "Medium",
            f"{share:.0f}% of baskets hold two items or fewer",
            "Introduce bundles and meal deals, and add checkout prompts for "
            "complementary items to raise items per basket.",
            f"Mean basket size is {mean:.2f} distinct items. Adding a quarter of an item to "
            f"the average basket would mean about {uplift:,.0f} more lines over the period.",
            f"{mean:.2f} items/basket",
        )

    def _outlook(self) -> pd.DataFrame:
        frame = self.forecasts.outlook("month", 3, "item", 25)
        if frame.empty:
            return frame
        return frame[frame["accuracy %"] >= MIN_ACCURACY]

    def _rising_items(self) -> Insight | None:
        frame = self._outlook()
        rising = frame[frame["trend"] == "Rising"] if not frame.empty else frame
        if rising.empty:
            return None
        lead = rising.iloc[0]
        return Insight(
            "Inventory",
            "High" if lead["change %"] >= 10 else "Medium",
            f"Demand rising for {_names(rising['item'].tolist(), 3)}",
            "Increase orders and shelf space for these items ahead of the next quarter to "
            "avoid stock-outs.",
            "; ".join(
                f"{r['item']} {r['change %']:+.1f}% (accuracy {r['accuracy %']:.0f}%)"
                for _, r in rising.head(5).iterrows()
            )
            + ". Forecast next 3 months against the last 3.",
            f"{lead['change %']:+.1f}% {lead['item']}",
        )

    def _falling_items(self) -> Insight | None:
        frame = self._outlook()
        falling = frame[frame["trend"] == "Falling"] if not frame.empty else frame
        if falling.empty:
            return None
        falling = falling.sort_values("change %")
        lead = falling.iloc[0]
        return Insight(
            "Inventory",
            "Medium",
            f"Demand falling for {_names(falling['item'].tolist(), 3)}",
            "Trim reorder quantities to cut waste, or test a promotion to find out whether "
            "the decline is price-driven.",
            "; ".join(
                f"{r['item']} {r['change %']:+.1f}% (accuracy {r['accuracy %']:.0f}%)"
                for _, r in falling.head(5).iterrows()
            )
            + ".",
            f"{lead['change %']:+.1f}% {lead['item']}",
        )

    def _anchor_items(self) -> Insight | None:
        top = self.analytics.top_items(3)
        if top.empty:
            return None
        share = top["basket_share_pct"].iloc[0]
        return Insight(
            "Store layout",
            "Medium",
            f"{_names(top['item_name'].tolist())} drive store traffic",
            "Never let these run out. Place them towards the back of the store so shoppers "
            "pass other ranges, and use them as anchors in promotions.",
            ", ".join(
                f"{r['item_name']} in {r['basket_share_pct']:.1f}% of baskets"
                for _, r in top.iterrows()
            )
            + ".",
            f"{share:.1f}% of baskets",
        )

    def _cross_sell(self) -> Insight | None:
        pairs = self.analytics.item_pairs(1000, 20)
        if pairs.empty:
            return None
        pairs = pairs.sort_values(["lift", "pair_count"], ascending=False)
        strong = pairs[pairs["lift"] >= 1.2]
        if not strong.empty:
            best = strong.head(3)
            well_supported = best["pair_count"].min() >= 50
            return Insight(
                "Cross-sell",
                "High" if well_supported else "Medium",
                "Item pairs bought together more than chance",
                "Shelve these pairs together, bundle them, or recommend one at checkout when "
                "the other is in the basket."
                + ("" if well_supported else " Samples are small, so run it as a trial first."),
                "; ".join(
                    f"{r['item_a']} + {r['item_b']}: lift {r['lift']:.2f}, "
                    f"{r['pair_count']} baskets"
                    for _, r in best.iterrows()
                )
                + ".",
                f"lift {best['lift'].iloc[0]:.2f}",
            )
        best = pairs.iloc[0]
        return Insight(
            "Cross-sell",
            "Low",
            "Item associations are weak: test before re-planning shelves",
            f"Trial {best['item_a']} + {best['item_b']} as a small, measurable promotion "
            "rather than moving ranges. Most pairs are driven by popular items, not by "
            "real affinity.",
            f"The strongest pair seen in 20+ baskets has lift {best['lift']:.2f} "
            f"({best['pair_count']} baskets). A lift near 1 means the pair is bought "
            "together about as often as chance predicts.",
            f"max lift {best['lift']:.2f}",
        )

    def _weekdays(self) -> Insight | None:
        days = self.analytics.weekdays()
        if days.empty:
            return None
        busiest = days.loc[days["baskets_per_day"].idxmax()]
        quietest = days.loc[days["baskets_per_day"].idxmin()]
        spread = (busiest["baskets_per_day"] / quietest["baskets_per_day"] - 1) * 100
        if spread >= 15:
            return Insight(
                "Staffing",
                "Medium",
                f"{busiest['day_name']} is the busiest day",
                f"Roster extra staff on {busiest['day_name']} and move promotions to "
                f"{quietest['day_name']} to smooth demand.",
                f"{busiest['baskets_per_day']:.1f} baskets per day on {busiest['day_name']} "
                f"against {quietest['baskets_per_day']:.1f} on {quietest['day_name']} "
                f"({spread:.0f}% more).",
                f"+{spread:.0f}% peak day",
            )
        return Insight(
            "Staffing",
            "Low",
            "Demand is even across the week",
            f"Keep staffing level through the week. Use {quietest['day_name']}, the quietest "
            "day, for deliveries, re-merchandising and trial promotions.",
            f"Baskets per day range from {quietest['baskets_per_day']:.1f} "
            f"({quietest['day_name']}) to {busiest['baskets_per_day']:.1f} "
            f"({busiest['day_name']}), only {spread:.0f}% apart.",
            f"{spread:.0f}% spread",
        )

    def _seasonality(self) -> Insight | None:
        monthly = self.analytics.monthly_activity()
        if len(monthly) < 12:
            return None
        frame = monthly.assign(month=pd.to_datetime(monthly["purchase_year_month"]).dt.month)
        profile = frame.groupby("month")["basket_count"].mean()
        peak, trough = int(profile.idxmax()), int(profile.idxmin())
        swing = (profile.max() / profile.min() - 1) * 100
        names = pd.Timestamp(2000, 1, 1)
        peak_name = (names + pd.DateOffset(months=peak - 1)).strftime("%B")
        trough_name = (names + pd.DateOffset(months=trough - 1)).strftime("%B")
        return Insight(
            "Seasonality",
            "Medium" if swing >= 15 else "Low",
            f"{peak_name} is the peak month, {trough_name} the quietest",
            f"Build stock and staffing from the month before {peak_name}, and plan "
            f"clearance or promotions for {trough_name}.",
            f"Average {profile.max():.0f} baskets in {peak_name} against {profile.min():.0f} "
            f"in {trough_name} ({swing:.0f}% swing), averaged over the years in the data.",
            f"{swing:.0f}% swing",
        )

    def _loyalty(self) -> Insight | None:
        repeat = self.analytics.repeat_purchases(5, 100)
        if repeat.empty:
            return None
        summary = self.analytics.summary()
        per_member = summary["basket_count"] / max(summary["member_count"], 1)
        lead = repeat.iloc[0]
        return Insight(
            "Loyalty",
            "Medium",
            f"Repeat buying centres on {_names(repeat['item_name'].tolist(), 3)}",
            "Build loyalty offers (multi-buy, member price, subscription) around these "
            "staples to bring members back more often.",
            f"{lead['item_name']}: {lead['repeat_rate_pct']:.1f}% of its buyers bought it on "
            f"more than one date. Members average {per_member:.1f} baskets over the period.",
            f"{lead['repeat_rate_pct']:.1f}% repeat",
        )

    def _range_review(self) -> Insight | None:
        least = self.analytics.least_items(40)
        if least.empty:
            return None
        slow = least[least["basket_count"] <= 10]
        if slow.empty:
            return None
        return Insight(
            "Range",
            "Low",
            f"{len(slow)} items sold in 10 baskets or fewer",
            "Review these for delisting or move them to order-on-request to free shelf "
            "space for growing lines.",
            f"Slowest: {_names(slow['item_name'].tolist(), 5)}.",
            f"{len(slow)} slow lines",
        )
