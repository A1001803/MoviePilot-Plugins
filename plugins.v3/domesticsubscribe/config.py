"""配置默认值、旧版本迁移与输入校验。"""

from .catalogue import KINDS, REGIONS, SOURCES

DEFAULTS = {
    "enabled": False, "onlyonce": False, "preview": True,
    "cron": "0 */6 * * *", "sources": list(SOURCES), "kinds": list(KINDS),
    "regions": ["CN"], "first_year": 2010, "last_year": "", "movie_last_year": 2026,
    "page_limit": 4, "review_limit": 20, "add_limit": 5,
}


def number(value, default, low, high):
    if value in (None, ""):
        return default
    value = int(value)
    if not low <= value <= high:
        raise ValueError(f"数值须在 {low} 至 {high} 之间")
    return value


def read_config(config):
    cfg = dict(config)
    for key, allowed in (("sources", SOURCES), ("kinds", KINDS), ("regions", REGIONS)):
        chosen = cfg.get(key)
        cfg[key] = tuple(k for k in allowed if isinstance(chosen, list) and k in chosen)
        if not cfg[key]:
            raise ValueError("至少选择一个来源、一种影视类型和一个地区")
    for key, low, high in (("first_year", 2010, 2199), ("last_year", 2010, 2199),
                           ("movie_last_year", 2010, 2199),
                           ("page_limit", 1, 12), ("review_limit", 5, 80), ("add_limit", 1, 30)):
        cfg[key] = number(cfg[key], DEFAULTS[key], low, high)
    for kind, key in (("tv", "last_year"), ("movie", "movie_last_year")):
        if kind in cfg["kinds"] and cfg[key] and cfg["first_year"] > cfg[key]:
            raise ValueError(f"{KINDS[kind]}截止年份须等于或晚于起始年份")
    return cfg



def migrate_settings(config):
    """保留用户配置，并迁移 v1.0.0 的旧年份区间。"""
    values = {**DEFAULTS, **(config or {})}
    migrated = False
    for key in ("first_year", "last_year"):
        prior = str(values[key]).strip()
        if prior.isdigit() and int(prior) < 2010:
            values[key] = DEFAULTS[key]
            migrated = True
    return values, migrated
