"""核验媒体身份、年份和首播日期，再通过宿主的订阅链写入。"""

from datetime import date
import re

from app.schemas import MediaType

from .catalogue import excluded, labels, title_key, year_of

MEDIA_TYPES = {"movie": MediaType.MOVIE, "tv": MediaType.TV}
REGION_CODES = {
    "CN": "CN", "中国": "CN", "中国大陆": "CN", "中国内地": "CN", "大陆": "CN", "内地": "CN",
    "HK": "HK", "香港": "HK", "中国香港": "HK",
    "TW": "TW", "台湾": "TW", "中国台湾": "TW",
}
CATEGORIES_OUTSIDE_SCOPE = {16, 99, 10763, 10764, 10767}
NOT_RELEASED = {"planned", "in production", "post production", "rumored",
                "即将上映", "即将开播", "未定档", "待播", "未上映"}
AIRED_SERIES = {"returning series", "ended", "canceled", "已播出", "连载中", "已完结"}


def premiere_date(media, season):
    if media.type == MediaType.TV and season and season > 1:
        info = next((entry for entry in (getattr(media, "season_info", None) or [])
                     if isinstance(entry, dict) and str(entry.get("season_number")) == str(season)), {})
        value = info.get("air_date")
    elif media.type == MediaType.TV:
        value = getattr(media, "first_air_date", None) or getattr(media, "release_date", None)
    else:
        value = getattr(media, "release_date", None)
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def has_premiered(media, season, year, today):
    if year > today.year:
        return False
    premiere = premiere_date(media, season)
    if premiere:
        return premiere <= today
    status = str(getattr(media, "status", None) or "").strip().casefold()
    if status in NOT_RELEASED:
        return False
    return (year < today.year or media.type != MediaType.TV
            or (season == 1 and status in AIRED_SERIES))


def media_regions(media):
    def codes(values):
        result = set()
        for value in labels(values):
            if isinstance(value, dict):
                value = value.get("iso_3166_1") or value.get("name")
            if isinstance(value, str):
                value = value.strip()
                result.add(REGION_CODES.get(value, value))
        return result

    origin = codes(media.origin_country)
    production = codes(media.production_countries)
    if media.type == MediaType.TV and origin:
        return origin
    if production or origin:
        return production | origin
    return codes((media.douban_info or {}).get("countries"))


def matches_scope(media, regions):
    genres = [genre.get("name") for genre in media.genres if isinstance(genre, dict)]
    douban_genres = labels((media.douban_info or {}).get("genres"))
    return (not media.adult and not CATEGORIES_OUTSIDE_SCOPE.intersection(media.genre_ids)
            and not excluded(genres + list(douban_genres))
            and bool(set(regions).intersection(media_regions(media))))


def series_season(media, meta):
    if media.type != MediaType.TV:
        return None, year_of(media.year)
    season = meta.begin_season or media.season or 1
    season_year = (media.season_years or {}).get(season)
    if not season_year and season == 1:
        season_year = media.year
    return season, year_of(season_year)


def year_distance(candidate, year):
    if year is None:
        return None
    if candidate.year is None:
        return 0 if candidate.low <= year <= candidate.high else None
    distance = abs(candidate.year - year)
    margin = 1 if candidate.source == "iqiyi" else 0
    return distance if distance <= margin else None


def media_titles(media, season=None):
    titles = [
        media.title, media.original_title, media.original_name, media.en_title,
        media.hk_title, media.tw_title, *(media.names or []),
    ]
    if season and media.season == season and media.title:
        titles.append(re.sub(r"\s*第[一二三四五六七八九十百两\d]+季\s*$", "", media.title))
    return {title_key(title) for title in titles if isinstance(title, str) and title_key(title)}


def resolve_candidate(gateway, candidate):
    mtype = MEDIA_TYPES[candidate.kind]
    meta = gateway.new_meta(candidate.title)
    meta.type = mtype
    meta.year = str(candidate.year) if candidate.year and candidate.source != "iqiyi" else None
    accepted_names = {title_key(candidate.title)}
    if mtype == MediaType.TV and meta.begin_season and meta.name:
        accepted_names.add(title_key(meta.name))
        if meta.begin_season > 1:
            meta.year = None
    for source in gateway.sources:
        exact = gateway.catalogue_identity(candidate, source, mtype)
        prefetched = gateway.lookup(meta, mtype, source, exact) if exact else None
        found = [prefetched] if prefetched else gateway.search(meta, source)
        matches = {}
        for entry in found:
            if (not entry or entry.type != mtype
                    or not media_titles(entry, meta.begin_season).intersection(accepted_names)):
                continue
            distance = year_distance(candidate, year_of(entry.year))
            if distance is None and not meta.begin_season:
                continue
            media_source, media_id = gateway.identity(entry)
            if media_source == source and media_id:
                matches[media_id] = (distance if distance is not None else 2, entry)
        if matches:
            best_distance = min(value[0] for value in matches.values())
            matches = {key: value[1] for key, value in matches.items() if value[0] == best_distance}
        if len(matches) > 1:
            return None
        if not matches:
            continue
        media_id, entry = next(iter(matches.items()))
        detail = prefetched or gateway.lookup(meta, mtype, source, media_id)
        if not detail or detail.type != mtype:
            continue
        if not media_titles(detail, meta.begin_season).intersection(accepted_names):
            continue
        if gateway.identity(detail) != (source, media_id):
            continue
        season, year = series_season(detail, meta)
        if year_distance(candidate, year) is None:
            continue
        if not candidate.low <= year <= candidate.high:
            return None
        meta.begin_season = season
        meta.year = str(year)
        return detail, meta, season, year
    return None


def review_candidate(mp, candidate, cfg, cancel, posted, today, logger, record):
    try:
        resolution = resolve_candidate(mp, candidate)
        if not resolution:
            return "未匹配或同名"
        media, meta, season, year = resolution
        if not matches_scope(media, cfg["regions"]):
            return "已过滤"
        if not has_premiered(media, season, year, today):
            return "待播或播出日期待确认"
        source, identity = mp.identity(media)
        key = f"{source}:{identity}:{candidate.kind}:{season or 0}"
        title_id = f"{candidate.kind}:{title_key(media.title)}:{year}:{season or 0}"
        if key in posted or title_id in posted.values() or mp.already_present(media, meta):
            return "已入库或已订阅"
        if cfg["preview"]:
            posted[key] = title_id
            return "符合订阅条件"
        if cancel.is_set():
            return "已停止"
        subscribed, reason = mp.add(media, season)
        if not subscribed:
            logger.warning(f"国产影视自动订阅：{candidate.title} 写入未成功：{reason}")
            return "写入失败"
        posted[key] = title_id
        record.update(title=media.title, year=year, season=season, subscription_id=subscribed)
        return "新增"
    except Exception as error:
        logger.warning(f"国产影视自动订阅：{candidate.title} 核验或写入失败：{error}")
        return "核验失败"
