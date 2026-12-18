"""
What Jarvis can do with ENSOBlue.

Each skill is one of two tiers:
- READ      runs immediately; only reads ENSOBlue data
- APPROVAL  changes something or spends money; Jarvis only queues it (pending.py)
            and it runs after the owner approves

ENSOBlue enforces the same limits on its side: the service token cannot delete,
change settings, see account keys or activate campaigns, whatever Jarvis asks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from .client import EnsoBlueClient, EnsoBlueError

STALE_DAYS = 14
MAX_LIST = 25


class Tier(str, Enum):
    READ = "read"
    APPROVAL = "approval"


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    input_schema: dict
    tier: Tier
    run: Callable[[EnsoBlueClient, dict], Any]
    # APPROVAL skills: one line telling the owner what approving will do
    describe: Callable[[dict], str] | None = None

    def tool_definition(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


# ----------------------------------------------------------------- helpers

def _num(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def _age_days(timestamp: str | None, now: datetime | None = None) -> float | None:
    if not timestamp:
        return None
    text = timestamp.strip().replace(" ", "T").replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)  # SQLite timestamps are UTC
    return ((now or datetime.now(timezone.utc)) - moment).total_seconds() / 86400


def product_view(p: dict) -> dict:
    """The fields that matter for decisions, without empty noise."""
    age = _age_days(p.get("last_updated"))
    view = {
        "id": p.get("id"),
        "product_id": p.get("product_id"),
        "name": p.get("product_name"),
        "vendor": p.get("vendor_name"),
        "marketplace": p.get("marketplace") or "ClickBank",  # ENSOBlue's default for old products
        "category": p.get("category"),
        "gravity": _num(p.get("gravity")),
        "average_sale": _num(p.get("average_sale")),
        "initial_sale": _num(p.get("initial_sale")),
        "commission_percent": _num(p.get("commission_percent")),
        "epc": _num(p.get("epc")),
        "conversion_rate": _num(p.get("conversion_rate")),
        "refund_rate": _num(p.get("refund_rate")),
        "profitability_score": _num(p.get("profitability_score")),
        "roas_estimate": _num(p.get("roas_estimate")),
        "lifecycle_stage": p.get("lifecycle_stage"),
        "product_url": p.get("product_url"),
        "last_updated": p.get("last_updated"),
        "data_is_stale": age is not None and age > STALE_DAYS,
    }
    results = your_results(p)
    if results:
        view["your_results"] = results
    return {k: v for k, v in view.items() if v is not None}


def your_results(p: dict) -> dict | None:
    """The owner's own results for a product from its marketplace's API, if synced.

    clicks or sales are absent when the marketplace doesn't report them (Digistore24 has
    no clicks per product), which is different from 0.
    """
    r = p.get("yourResults")
    if r:
        view = {"marketplace": r.get("marketplace"), "period_days": r.get("periodDays"),
                "clicks": r.get("clicks"), "net_sales": r.get("sales"), "net_earnings": _num(r.get("revenue")),
                "refunds": r.get("refunds"), "earnings_per_click": _num(r.get("earningsPerClick")),
                "refund_rate": _num(r.get("refundRate")), "synced_at": r.get("syncedAt")}
    elif p.get("cb_synced_at"):  # ENSOBlue from before marketplaces were generic
        view = {"marketplace": "clickbank", "period_days": p.get("cb_period_days"), "clicks": p.get("cb_hops"),
                "net_sales": p.get("cb_net_sales"), "net_earnings": _num(p.get("cb_net_sale_amount")),
                "earnings_per_click": _num(p.get("cb_earnings_per_hop")),
                "refund_rate": _num(p.get("cb_refund_rate")), "synced_at": p.get("cb_synced_at")}
    else:
        return None
    return {k: v for k, v in view.items() if v is not None}


def campaign_view(c: dict, full: bool = False) -> dict:
    view = {
        "id": c.get("id"),
        "name": c.get("name"),
        "status": c.get("status"),
        "marketplace": c.get("marketplace"),
        "product": c.get("productTitle"),
        "tracking_id": c.get("trackingId"),
        "tracking_link": c.get("trackingLink") or c.get("hoplink"),
        "results_from": c.get("resultsSource"),
        "tracked_by": c.get("trackedBy") or None,
        "impressions": c.get("impressions"),
        "clicks": c.get("clicks"),
        "ctr_percent": c.get("ctr"),
        "conversions": c.get("conversions"),
        "revenue": c.get("revenue"),
        "spend": c.get("spend"),
        "roi_percent": c.get("roi"),
        "created": c.get("created"),
        "updated": c.get("lastUpdated"),
    }
    if full:
        view.update({"ad_type": c.get("adType"), "product_url": c.get("productUrl"), "vendor": c.get("vendor"),
                     "headline": c.get("headline"), "primary_text": c.get("primaryText"),
                     "description": c.get("description"), "tracking": c.get("tracking")})
    return {k: v for k, v in view.items() if v not in (None, "")}


def _limit(params: dict, default: int = 10) -> int:
    try:
        return max(1, min(int(params.get("limit") or default), MAX_LIST))
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------- READ skills

def marketplace_view(m: dict) -> dict:
    last = m.get("lastRun") or {}
    view = {
        "key": m.get("key"),
        "name": m.get("name"),
        "set_up": m.get("configured"),
        "missing_settings": m.get("missing") or None,
        "accounts": m.get("accounts") if m.get("configured") else None,
        "sync_every_hours": m.get("intervalHours"),
        "period_days": m.get("periodDays"),
        "clicks_are": m.get("clickLabel"),
        "tracks_campaigns": m.get("tracksCampaigns"),
        "last_sync": {"at": last.get("finished_at") or last.get("started_at"), "ok": last.get("ok"),
                      "message": last.get("message")} if last else None,
        "last_successful_sync": m.get("lastSuccessAt"),
    }
    return {k: v for k, v in view.items() if v is not None}


def platform_status(client: EnsoBlueClient, params: dict) -> dict:
    health = client.health()
    return {
        "ensoblue": health.get("status"),
        "ai_service_online": health.get("ai_service_online"),
        "ai_keys": health.get("ai_services"),
        "marketplaces": [marketplace_view(m) for m in client.marketplaces()],
    }


PRODUCT_SORTS = ["profitability_score", "gravity", "epc", "average_sale", "commission_percent",
                 "your_net_earnings", "last_updated"]


def find_products(client: EnsoBlueClient, params: dict) -> dict:
    products = [product_view(p) for p in client.products()]
    query = str(params.get("query") or "").strip().lower()
    category = str(params.get("category") or "").strip().lower()
    marketplace = str(params.get("marketplace") or "").strip().lower()
    min_gravity = _num(params.get("min_gravity"))

    def keep(p: dict) -> bool:
        text = " ".join(str(p.get(k) or "") for k in ("name", "vendor", "product_id", "category")).lower()
        if query and query not in text:
            return False
        if category and category not in str(p.get("category") or "").lower():
            return False
        if marketplace and marketplace != str(p.get("marketplace") or "").lower():
            return False
        if min_gravity is not None and (p.get("gravity") or 0) < min_gravity:
            return False
        return True

    matches = [p for p in products if keep(p)]
    sort_by = params.get("sort_by") if params.get("sort_by") in PRODUCT_SORTS else "profitability_score"
    if sort_by == "your_net_earnings":
        key = lambda p: (p.get("your_results") or {}).get("net_earnings") or 0
    elif sort_by == "last_updated":
        key = lambda p: p.get("last_updated") or ""
    else:
        key = lambda p: p.get(sort_by) or 0
    matches.sort(key=key, reverse=True)
    limit = _limit(params)
    return {"total_products": len(products), "matching": len(matches), "sorted_by": sort_by,
            "products": matches[:limit]}


def get_product(client: EnsoBlueClient, params: dict) -> dict:
    product = client.product(int(params["id"]))
    view = product_view(product)
    view["notes"] = product.get("notes")
    return view


def list_campaigns(client: EnsoBlueClient, params: dict) -> dict:
    campaigns = client.campaigns()
    status = str(params.get("status") or "").strip().lower()
    if status:
        campaigns = [c for c in campaigns if str(c.get("status", "")).lower() == status]
    sort_by = params.get("sort_by") if params.get("sort_by") in {"revenue", "roi", "conversions", "created"} else "revenue"
    campaigns.sort(key=lambda c: c.get(sort_by) or 0, reverse=True)
    limit = _limit(params)
    return {"matching": len(campaigns), "sorted_by": sort_by,
            "campaigns": [campaign_view(c) for c in campaigns[:limit]]}


def get_campaign(client: EnsoBlueClient, params: dict) -> dict:
    return campaign_view(client.campaign(int(params["id"])), full=True)


def performance_summary(client: EnsoBlueClient, params: dict) -> dict:
    campaigns = client.campaigns()
    products = [product_view(p) for p in client.products()]
    revenue = sum(c.get("revenue") or 0 for c in campaigns)
    spend = sum(c.get("spend") or 0 for c in campaigns)
    earning = [p for p in products if _has_activity(p.get("your_results"))]
    earning.sort(key=lambda p: p["your_results"].get("net_earnings") or 0, reverse=True)
    by_status: dict[str, int] = {}
    for c in campaigns:
        by_status[c.get("status", "?")] = by_status.get(c.get("status", "?"), 0) + 1
    return {
        "campaigns": {
            "count": len(campaigns),
            "by_status": by_status,
            "tracked_by_a_marketplace": sum(1 for c in campaigns if c.get("resultsSource") not in (None, "manual")),
            "revenue": round(revenue, 2),
            "spend": round(spend, 2),
            "roi_percent": round((revenue - spend) * 100 / spend) if spend else None,
            "clicks": sum(c.get("clicks") or 0 for c in campaigns),
            # Campaigns whose marketplace doesn't report sales per tracking ID count as unknown, not 0
            "conversions": sum(c.get("conversions") or 0 for c in campaigns),
            "campaigns_with_unknown_conversions": sum(1 for c in campaigns if c.get("conversions") is None) or None,
            "top_by_revenue": [campaign_view(c) for c in sorted(campaigns, key=lambda c: c.get("revenue") or 0,
                                                                   reverse=True)[:5]],
        },
        "products": {
            "count": len(products),
            "stale_over_14_days": sum(1 for p in products if p.get("data_is_stale")),
            "with_your_marketplace_activity": len(earning),
            "top_by_your_earnings": earning[:5],
        },
        "marketplaces": marketplace_rows(client),
    }


def _has_activity(results: dict | None) -> bool:
    return bool(results) and bool(results.get("clicks") or results.get("net_sales") or results.get("refunds"))


def marketplace_rows(client: EnsoBlueClient) -> list[dict] | None:
    """ENSOBlue's per-marketplace breakdown, best earner first (None from ENSOBlue versions without it)."""
    rows = client.analytics().get("byMarketplace")
    if rows is None:
        return None
    out = []
    for m in rows:
        products, campaigns, last = m.get("products") or {}, m.get("campaigns") or {}, m.get("lastSync") or {}
        view = {
            "key": m.get("key"), "name": m.get("name"), "set_up": m.get("configured"),
            "product_earnings": _num(products.get("earnings")),
            "product_sales": products.get("sales"),
            "product_clicks": products.get("clicks"),
            "products_with_activity": products.get("withActivity"),
            "period_days": products.get("periodDays"),
            "tracked_campaigns": campaigns.get("tracked"),
            "campaign_clicks": campaigns.get("clicks"),
            "campaign_sales": campaigns.get("sales"),
            "campaign_revenue": _num(campaigns.get("revenue")),
            "clicks_are": m.get("clickLabel"),
            "last_sync": {"at": last.get("at"), "ok": last.get("ok")} if last else None,
        }
        out.append({k: v for k, v in view.items() if v is not None})
    return out


def marketplace_breakdown(client: EnsoBlueClient, params: dict) -> dict:
    rows = marketplace_rows(client)
    if rows is None:
        raise ValueError("This ENSOBlue version has no per-marketplace breakdown; update ENSOBlue")
    return {
        "note": "product_* figures come from each marketplace's product reports and campaign_* from its "
                "tracking-ID reports; they overlap (a campaign sale is also a product sale), so never add them. "
                "A missing figure means that marketplace doesn't report it.",
        "marketplaces": rows,
    }


def recent_activity(client: EnsoBlueClient, params: dict) -> dict:
    limit = max(1, min(int(params.get("limit") or 20), 50))
    return {"activity": client.activity(limit)}


# ----------------------------------------------------------------- APPROVAL skills

CAMPAIGN_FIELDS = {
    "name": "name", "product_title": "productTitle", "product_url": "productUrl",
    "marketplace": "marketplace", "ad_type": "adType", "vendor": "vendor",
    "affiliate_account": "affiliateAccount", "headline": "headline",
    "primary_text": "primaryText", "description": "description",
}


def create_draft_campaign(client: EnsoBlueClient, params: dict) -> dict:
    fields = {api: str(params[key]) for key, api in CAMPAIGN_FIELDS.items() if params.get(key) not in (None, "")}
    if not fields.get("name"):
        raise ValueError("A campaign needs a name")
    return campaign_view(client.create_draft_campaign(fields), full=True)


def run_marketplace_sync(client: EnsoBlueClient, params: dict) -> dict:
    key = str(params.get("marketplace") or "").strip().lower()
    if key in ("", "all"):
        ready = [m["key"] for m in client.marketplaces() if m.get("configured")]
        if not ready:
            raise ValueError("No marketplace is set up in ENSOBlue yet")
        results = {}
        for market in ready:
            try:
                results[market] = client.run_marketplace_sync(market)
            except EnsoBlueError as exc:
                if exc.timed_out:  # unknown outcome: report it as such rather than as a failure
                    raise
                results[market] = {"ok": False, "message": str(exc)}
        return results
    return client.run_marketplace_sync(key)


def _describe_sync(params: dict) -> str:
    key = str(params.get("marketplace") or "").strip().lower()
    return "Sync every set-up marketplace now" if key in ("", "all") else f"Run a {key} stats sync now"


AUDIENCE_FIELDS = ("ad_type", "awareness_level", "copy_angle", "tone", "age_range", "gender",
                   "include_testimonials", "include_guarantee", "include_bonus")


def generate_ad_copy(client: EnsoBlueClient, params: dict) -> dict:
    product = {"title": params.get("product_title"), "category": params.get("category"),
               "url": params.get("product_url"), "marketplaces": [params["marketplace"]] if params.get("marketplace") else []}
    audience = {k: params[k] for k in AUDIENCE_FIELDS if params.get(k) not in (None, "")}
    audience["compliance_mode"] = True  # always: no invented claims or figures
    return client.generate_ad_copy(product, audience)


# ----------------------------------------------------------------- registry

_STR = {"type": "string"}

SKILLS: dict[str, Skill] = {s.name: s for s in [
    Skill("ensoblue_status",
          "Check ENSOBlue: whether it is up, which AI keys work, and each affiliate marketplace's stats sync "
          "(whether it is set up, accounts, schedule, last sync and its result).",
          {"type": "object", "properties": {}}, Tier.READ, platform_status),
    Skill("find_products",
          "Search the affiliate products researched in ENSOBlue. Filters are optional. Returns marketplace "
          "metrics (gravity, average sale, commission, EPC, refund rate, profitability score), whether the "
          "data is stale (over 14 days old), and your_results: the owner's own results for the product from its "
          "marketplace's API when synced (clicks, net sales, net earnings, refund rate). "
          "Marketplace metrics are imported by the owner from marketplace exports, not live.",
          {"type": "object", "properties": {
              "query": {"type": "string", "description": "Text to find in the name, vendor, ID or category"},
              "category": _STR, "marketplace": {"type": "string", "description": "e.g. ClickBank, Digistore24"},
              "min_gravity": {"type": "number"},
              "sort_by": {"type": "string", "enum": PRODUCT_SORTS},
              "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIST}}},
          Tier.READ, find_products),
    Skill("get_product", "Full details of one product, by its ENSOBlue id (the 'id' field from find_products).",
          {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
          Tier.READ, get_product),
    Skill("list_campaigns",
          "List ENSOBlue campaigns with their results (clicks, conversions, revenue, spend, CTR, ROI), "
          "tracking ID and tracking link. results_from is a marketplace key (e.g. 'clickbank', 'digistore24') "
          "when clicks, conversions and revenue are synced from that marketplace by tracking ID, 'marketplaces' "
          "when summed over several (see tracked_by), or 'manual' when the owner typed them in. Missing "
          "conversions mean the marketplace doesn't report them, not zero.",
          {"type": "object", "properties": {
              "status": {"type": "string", "enum": ["Active", "Paused", "Draft"]},
              "sort_by": {"type": "string", "enum": ["revenue", "roi", "conversions", "created"]},
              "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIST}}},
          Tier.READ, list_campaigns),
    Skill("get_campaign", "Full details of one campaign including its ad copy, by campaign id.",
          {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
          Tier.READ, get_campaign),
    Skill("performance_summary",
          "Overall picture: campaign totals (revenue, spend, ROI, clicks, conversions, counts by status), top "
          "campaigns, how many products have stale data, the products earning the owner the most, and the "
          "per-marketplace breakdown.",
          {"type": "object", "properties": {}}, Tier.READ, performance_summary),
    Skill("marketplace_breakdown",
          "Compare the affiliate marketplaces (ClickBank, Digistore24, ...): for each, the owner's product "
          "earnings and sales, tracked campaigns with their clicks and revenue, and the last sync. Use it for "
          "questions like which marketplace earns the most.",
          {"type": "object", "properties": {}}, Tier.READ, marketplace_breakdown),
    Skill("recent_activity", "Recent actions recorded in ENSOBlue's activity log (Jarvis's calls and the owner's changes).",
          {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50}}},
          Tier.READ, recent_activity),

    Skill("create_draft_campaign",
          "Propose a new campaign in ENSOBlue. It is created as a Draft, and only after the owner approves. "
          "Include the ad copy if you have it.",
          {"type": "object", "properties": {
              "name": _STR, "product_title": _STR, "product_url": _STR,
              "marketplace": {"type": "string", "description": "e.g. ClickBank, Digistore24"},
              "ad_type": {"type": "string", "description": "e.g. facebook-ad, google-ad, email"},
              "vendor": {"type": "string", "description": "The product's ID on its marketplace, for the tracking "
                                                          "link (ClickBank vendor nickname, Digistore24 product ID)"},
              "affiliate_account": {"type": "string", "description": "The owner's account name on that marketplace"},
              "headline": _STR, "primary_text": _STR, "description": _STR},
           "required": ["name"]},
          Tier.APPROVAL, create_draft_campaign,
          lambda p: f"Create Draft campaign \"{p.get('name', '?')}\"" + (f" for {p['product_title']}" if p.get("product_title") else "")),
    Skill("run_marketplace_sync",
          "Propose pulling the latest stats from a marketplace now, or from every set-up marketplace (each also "
          "syncs on its own every few hours). Runs after the owner approves.",
          {"type": "object", "properties": {
              "marketplace": {"type": "string",
                              "description": "Marketplace key from ensoblue_status (e.g. clickbank, digistore24), "
                                             "or 'all' for every set-up marketplace (the default)"}}},
          Tier.APPROVAL, run_marketplace_sync, _describe_sync),
    Skill("generate_ad_copy",
          "Propose having ENSOBlue's AI write an ad (headline, primary text, description) for a product, in "
          "compliance mode. This uses paid AI credits, so it runs only after the owner approves.",
          {"type": "object", "properties": {
              "product_title": _STR, "category": _STR, "product_url": _STR, "marketplace": _STR,
              "ad_type": {"type": "string", "description": "e.g. facebook-ad, google-ad, native-ad"},
              "awareness_level": _STR, "copy_angle": _STR, "tone": _STR, "age_range": _STR, "gender": _STR,
              "include_testimonials": {"type": "boolean"}, "include_guarantee": {"type": "boolean"},
              "include_bonus": {"type": "boolean"}},
           "required": ["product_title"]},
          Tier.APPROVAL, generate_ad_copy,
          lambda p: f"Generate ad copy for {p.get('product_title', '?')} (uses AI credits)"),
]}


def tool_definitions() -> list[dict]:
    return [skill.tool_definition() for skill in SKILLS.values()]
