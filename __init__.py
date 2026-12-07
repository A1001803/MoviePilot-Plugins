"""MoviePilot V3 plugin for domestic film and drama subscriptions."""

from collections import Counter
from dataclasses import asdict
from datetime import date, datetime
import re
from threading import Event, Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from app.chain.download import DownloadChain
from app.chain.media import MediaChain
from app.chain.subscribe import SubscribeChain
from app.schemas import MediaSource, MediaType
from app.sdk import scheduler
from app.sdk.config import settings
from app.sdk.logging import logger
from app.sdk.media import MetaInfo, resolve_media_identity
from app.sdk.plugin import _PluginBase

from .catalogue import (KINDS, REGIONS, SOURCES, Candidate, Catalogue, build_jobs,
                        excluded, labels, recent_tv_jobs, title_key, year_of)

DEFAULTS = {
    "enabled": False, "onlyonce": False, "preview": True,
    "cron": "0 */6 * * *", "sources": list(SOURCES), "kinds": list(KINDS),
    "regions": ["CN"], "first_year": 2010, "last_year": "", "movie_last_year": 2026,
    "page_limit": 4, "review_limit": 20, "add_limit": 5,
}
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


def number(value, default, low, high):
    if value in (None, ""):
        return default
    value = int(value)
    if not low <= value <= high:
        raise ValueError(f"数值须在 {low} 至 {high} 之间")
    return value


def current_time():
    try:
        return datetime.now(ZoneInfo(settings.TZ))
    except ZoneInfoNotFoundError:
        return datetime.now().astimezone()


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


class MoviePilotMedia:
    def __init__(self):
        self.media = MediaChain()
        self.download = DownloadChain()
        self.subscribe = SubscribeChain()

    def resolve(self, candidate):
        mtype = MEDIA_TYPES[candidate.kind]
        meta = MetaInfo(candidate.title)
        meta.type = mtype
        meta.year = str(candidate.year) if candidate.year and candidate.source != "iqiyi" else None
        accepted_names = {title_key(candidate.title)}
        if mtype == MediaType.TV and meta.begin_season and meta.name:
            accepted_names.add(title_key(meta.name))
            if meta.begin_season > 1:
                meta.year = None
        for source in (MediaSource.TMDB, MediaSource.Douban):
            if source == MediaSource.Douban and candidate.douban_id:
                found = [self.media.recognize_media(meta=meta, mtype=mtype, media_source=source,
                                                    media_id=candidate.douban_id)]
            else:
                found = self.media.search_medias(meta=meta, media_source=source) or []
            matches = {}
            for entry in found:
                if (not entry or entry.type != mtype
                        or not media_titles(entry, meta.begin_season).intersection(accepted_names)):
                    continue
                distance = year_distance(candidate, year_of(entry.year))
                if distance is None and not meta.begin_season:
                    continue
                media_source, media_id = resolve_media_identity(media=entry)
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
            detail = entry if source == MediaSource.Douban and candidate.douban_id else (
                self.media.recognize_media(meta=meta, mtype=mtype, media_source=source, media_id=media_id)
            )
            if not detail or detail.type != mtype:
                continue
            if not media_titles(detail, meta.begin_season).intersection(accepted_names):
                continue
            if resolve_media_identity(media=detail) != (source, media_id):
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

    def already_present(self, media, meta):
        if self.subscribe.exists(mediainfo=media, meta=meta):
            return True
        present, _ = self.download.get_no_exists_info(
            meta=meta, mediainfo=media, raise_on_query_failure=True,
        )
        return present

    def add(self, media, season):
        source, identity = resolve_media_identity(media=media)
        return self.subscribe.add(
            title=media.title, year=media.year, mtype=media.type, season=season,
            media_source=source, media_id=identity, username="国产影视自动订阅",
            message=False, exist_ok=False,
        )


class DomesticSubscribe(_PluginBase):
    plugin_name = "国产影视自动订阅"
    plugin_desc = "回补 2010 年以来的国产电影和电视剧，优先订阅新播出剧集。"
    plugin_icon = "domesticsubscribe.png"
    plugin_version = "1.1.0"
    plugin_author = "DomesticSubscribe Contributors"
    author_url = ""
    plugin_config_prefix = "domesticsubscribe_"
    plugin_order = 30
    auth_level = 2

    def __init__(self):
        super().__init__()
        self._config = dict(DEFAULTS)
        self._run_lock = Lock()
        self._cancel = Event()

    def init_plugin(self, config=None):
        self.stop_service()
        self._cancel = Event()
        self._config = {**DEFAULTS, **(config or {})}
        migrated = False
        for key in ("first_year", "last_year"):
            prior = str(self._config[key]).strip()
            if prior.isdigit() and int(prior) < 2010:
                self._config[key] = DEFAULTS[key]
                migrated = True
        if migrated:
            self.update_config(self._config)
        if self._config["onlyonce"]:
            try:
                self._settings()
                if scheduler.add_plugin_once_job(
                    self.__class__.__name__, "refresh_once", self.refresh, self.plugin_name, delay_seconds=3
                ):
                    self._config["onlyonce"] = False
                    self.update_config(self._config)
                else:
                    logger.warning(f"{self.plugin_name}：宿主调度器还未就绪，可在插件配置中重新提交。")
            except ValueError as error:
                self._config["onlyonce"] = False
                self.update_config(self._config)
                self.save_data("last_run", {"summary": f"配置错误：{error}", "sources": {}, "items": []})

    def _settings(self):
        cfg = dict(self._config)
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

    def get_state(self):
        return bool(self._config["enabled"])

    def get_service(self):
        if not self.get_state():
            return []
        try:
            self._settings()
            trigger = CronTrigger.from_crontab(self._config["cron"], timezone=settings.TZ)
        except (ValueError, AttributeError, TypeError) as error:
            logger.error(f"{self.plugin_name}：配置无效：{error}")
            return []
        return [{"id": f"{self.__class__.__name__}.refresh", "name": self.plugin_name,
                 "trigger": trigger, "func": self.refresh, "kwargs": {}}]

    def stop_service(self):
        self._cancel.set()
        scheduler.remove_plugin_once_job(self.__class__.__name__, "refresh_once")

    def get_api(self):
        return []

    def get_form(self):
        def field(component, key, label, **props):
            return {"component": "VCol", "props": {"cols": 12, "md": 6}, "content": [
                {"component": component, "props": {"model": key, "label": label, **props}},
            ]}

        def select(key, label, options):
            return field("VSelect", key, label, multiple=True, chips=True,
                         items=[{"title": name, "value": value} for value, name in options.items()])

        controls = [
            field("VSwitch", "enabled", "启用定时订阅"),
            field("VSwitch", "preview", "预览模式（只检查，不写入订阅）"),
            field("VSwitch", "onlyonce", "保存后立即执行一次"),
            field("VCronField", "cron", "执行周期"),
            select("sources", "片库来源", SOURCES),
            select("kinds", "影视类型", KINDS),
            select("regions", "出品地区", {"CN": "中国大陆", "HK": "中国香港", "TW": "中国台湾"}),
            field("VTextField", "first_year", "起始年份（含）", type="number"),
            field("VTextField", "last_year", "电视剧截止年份（留空则持续追更）", type="number"),
            field("VTextField", "movie_last_year", "电影截止年份（含）", type="number"),
            field("VTextField", "page_limit", "每个筛选组合最多翻页数", type="number"),
            field("VTextField", "review_limit", "每轮最多核验条目", type="number"),
            field("VTextField", "add_limit", "每轮最多新增订阅", type="number"),
        ]
        return [{"component": "VForm", "content": [{"component": "VRow", "content": controls}]}], dict(DEFAULTS)

    def get_page(self):
        report = self.get_data("last_run") or {}
        overview = report.get("summary") or "暂无运行记录。保存配置时可勾选「立即执行一次」。"
        return [
            {"component": "VAlert", "props": {"type": "info", "variant": "tonal", "text": overview}},
            {"component": "VList", "content": [
                {"component": "VListItem", "props": {"title": SOURCES[source], "subtitle": outcome}}
                for source, outcome in report.get("sources", {}).items() if source in SOURCES
            ] + [
                {"component": "VListItem", "props": {"title": entry["title"], "subtitle": entry["result"]}}
                for entry in report.get("items", [])
            ]},
        ]

    def refresh(self):
        cancel = self._cancel
        if cancel.is_set() or not self._run_lock.acquire(blocking=False):
            return
        try:
            self._refresh(self._settings(), cancel)
        except Exception as error:
            logger.exception(f"{self.plugin_name}：执行失败")
            if not cancel.is_set():
                self.save_data("last_run", {"summary": f"运行失败：{error}", "sources": {}, "items": []})
        finally:
            self._run_lock.release()

    def _refresh(self, cfg, cancel):
        now = current_time()
        today = now.date()
        last_year = min(cfg["last_year"] or today.year, today.year)
        movie_last_year = min(cfg["movie_last_year"], today.year)
        end_by_kind = {"movie": movie_last_year, "tv": last_year}
        active_kinds = [kind for kind in cfg["kinds"] if cfg["first_year"] <= end_by_kind[kind]]
        if not active_kinds:
            self.save_data("last_run", {"summary": "尚未到达设定的起始年份。", "sources": {}, "items": []})
            return
        preview = cfg["preview"]
        state_key = "preview_cursor" if preview else "subscription_cursor"
        state = self.get_data(state_key) or {}
        signature = {key: cfg[key] for key in (
            "sources", "kinds", "regions", "first_year", "last_year", "movie_last_year", "page_limit",
        )}
        signature = {key: list(value) if isinstance(value, tuple) else value for key, value in signature.items()}
        if state.get("signature") != signature:
            state = {"signature": signature, "feeds": {}}

        catalog = Catalogue(cancelled=cancel.is_set)
        mp = MoviePilotMedia()
        seen = set()
        items, errors = [], {}
        recent_errors = {}
        totals = Counter()
        fetched = Counter()
        processed = Counter()
        feeds = state["feeds"]
        posted = dict(self.get_data("posted") or {})
        jobs = {source: build_jobs(source, active_kinds, cfg["regions"], cfg["first_year"],
                                   last_year, movie_high=movie_last_year)
                for source in cfg["sources"]}

        for source in cfg["sources"]:
            if cancel.is_set():
                return
            feed = feeds.setdefault(source, {"index": 0, "positions": {}, "pending": []})
            recent = feed.setdefault("recent", {"index": 0, "pending": [], "check_after": {}})
            latest_jobs = recent_tv_jobs(
                source, cfg["kinds"], cfg["regions"], cfg["first_year"], last_year, today,
            )
            if latest_jobs:
                index = recent["index"] % len(latest_jobs)
                recent["index"] = index + 1
                recent["check_after"] = {key: until for key, until in recent["check_after"].items()
                                         if until > now.timestamp()}
                try:
                    rows, _, _ = catalog.fetch(latest_jobs[index])
                except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
                    recent_errors[source] = f"新剧读取失败：{error}"
                    logger.warning(f"{self.plugin_name} {SOURCES[source]}：{recent_errors[source]}")
                else:
                    latest = {row.native_id: asdict(row) for row in rows
                              if row.native_id not in recent["check_after"]}
                    for row in recent["pending"]:
                        latest.setdefault(row["native_id"], row)
                    recent["pending"] = list(latest.values())[:80]
            if not jobs[source] or feed["pending"]:
                continue
            index = feed["index"] % len(jobs[source])
            job = jobs[source][index]
            feed["index"] = (index + 1) % len(jobs[source])
            position = feed["positions"].get(job.key, {})
            page = position.get("page", 1)
            try:
                rows, more, cursor = catalog.fetch(job, page, position.get("cursor"))
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
                errors[source] = f"读取失败（{KINDS[job.kind]} {job.low}–{job.high}，第 {page} 页）：{error}"
                logger.warning(f"{self.plugin_name} {SOURCES[source]}：{errors[source]}")
                continue
            fetched[source] += len(rows)
            previous = set(position.get("previous", []))
            feed["pending"] = [asdict(row) for row in rows if row.native_id not in previous]
            if source in ("youku", "tencent") and rows and not feed["pending"]:
                more = False
            if more:
                same_seed_page = source == "maoyan" and cursor is not None
                next_page = page if same_seed_page else page + 1
                if next_page <= cfg["page_limit"]:
                    feed["positions"][job.key] = {
                        "page": next_page, "cursor": cursor,
                        "previous": [row.native_id for row in rows],
                    }
                    continue
            feed["positions"].pop(job.key, None)

        if cancel.is_set():
            return
        self.save_data(state_key, state)
        while totals["核验"] < cfg["review_limit"] and not cancel.is_set():
            if not preview and totals["新增"] >= cfg["add_limit"]:
                break
            recent_sources = [source for source in cfg["sources"] if feeds[source]["recent"]["pending"]]
            history_sources = [source for source in cfg["sources"] if feeds[source]["pending"]]
            if not recent_sources and not history_sources:
                break
            slot = state.get("next_lane", 0)
            is_recent = bool(recent_sources and (not history_sources or slot != 2))
            available = recent_sources if is_recent else history_sources
            offset = state.get("next_source", 0) % len(cfg["sources"])
            order = cfg["sources"][offset:] + cfg["sources"][:offset]
            source = next(name for name in order if name in available)
            state["next_source"] = cfg["sources"].index(source) + 1
            feed = feeds[source]
            lane = feed["recent"] if is_recent else feed
            raw = lane["pending"].pop(0)
            candidate = Candidate(**raw)
            if candidate.key in seen:
                continue
            if recent_sources and history_sources:
                state["next_lane"] = (slot + 1) % 3
            seen.add(candidate.key)
            totals["核验"] += 1
            processed[source] += 1
            result = self._review(mp, candidate, cfg, cancel, posted, today)
            if is_recent:
                retry_delay = 3 * 3600 if result in ("待播或播出日期待确认", "未匹配或同名",
                                                    "写入失败", "核验失败") else 2 * 86400
                lane["check_after"][candidate.native_id] = now.timestamp() + retry_delay
            totals[result] += 1
            if result in ("符合订阅条件", "新增", "待播或播出日期待确认", "写入失败", "核验失败"):
                items.append({"title": candidate.title,
                              "result": f"{SOURCES[source]} · {KINDS[candidate.kind]} · {result}"})
            if result == "新增":
                while len(posted) > 3000:
                    posted.pop(next(iter(posted)))
                self.save_data("posted", posted)

        if cancel.is_set():
            return
        self.save_data(state_key, state)
        status = {}
        for source in cfg["sources"]:
            feed = feeds[source]
            detail = f"存量读取 {fetched[source]} 条，核验 {processed[source]} 条，"
            detail += f"新剧待核验 {len(feed['recent']['pending'])} 条，存量待核验 {len(feed['pending'])} 条"
            status[source] = "；".join(filter(None, (detail, recent_errors.get(source), errors.get(source))))
        years = "、".join(f"{KINDS[kind]} {cfg['first_year']}–{end_by_kind[kind]}" for kind in active_kinds)
        summary = f"{now:%Y-%m-%d %H:%M:%S %Z} · {years} · {'预览' if preview else '订阅'} · "
        summary += "，".join(f"{key} {count} 条" for key, count in totals.items() if count) or "本轮无候选"
        self.save_data("last_run", {"summary": summary, "sources": status, "items": items})
        logger.info(f"{self.plugin_name}：{summary}")

    @staticmethod
    def _review(mp, candidate, cfg, cancel, posted, today=None):
        try:
            resolution = mp.resolve(candidate)
            if not resolution:
                return "未匹配或同名"
            media, meta, season, year = resolution
            if not matches_scope(media, cfg["regions"]):
                return "已过滤"
            if not has_premiered(media, season, year, today or current_time().date()):
                return "待播或播出日期待确认"
            source, identity = resolve_media_identity(media=media)
            key = f"{source.value}:{identity}:{candidate.kind}:{season or 0}"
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
            return "新增"
        except Exception as error:
            logger.warning(f"国产影视自动订阅：{candidate.title} 核验或写入失败：{error}")
            return "核验失败"
