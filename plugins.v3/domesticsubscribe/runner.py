"""负责轮询新剧、分批补库、维护进度和订阅记录。"""

from collections import Counter
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .catalogue import KINDS, SOURCES, Candidate, Catalogue, build_jobs, recent_tv_jobs
from .subscription import review_candidate


def current_time(timezone):
    try:
        return datetime.now(ZoneInfo(timezone))
    except ZoneInfoNotFoundError:
        return datetime.now().astimezone()


def run_batch(plugin, cfg, cancel, gateway, logger):
    now = current_time(gateway.timezone)
    today = now.date()
    last_year = min(cfg["last_year"] or today.year, today.year)
    movie_last_year = min(cfg["movie_last_year"], today.year)
    end_by_kind = {"movie": movie_last_year, "tv": last_year}
    active_kinds = [kind for kind in cfg["kinds"] if cfg["first_year"] <= end_by_kind[kind]]
    if not active_kinds:
        plugin.save_data("last_run", {"summary": "尚未到达设定的起始年份。", "sources": {}, "items": []})
        return
    preview = cfg["preview"]
    state_key = "preview_cursor" if preview else "subscription_cursor"
    state = plugin.get_data(state_key) or {}
    signature = {key: cfg[key] for key in (
        "sources", "kinds", "regions", "first_year", "last_year", "movie_last_year", "page_limit",
    )}
    signature = {key: list(value) if isinstance(value, tuple) else value for key, value in signature.items()}
    if state.get("signature") != signature:
        state = {"signature": signature, "feeds": {}}

    catalog = Catalogue(cancelled=cancel.is_set)
    seen = set()
    items, errors = [], {}
    recent_errors = {}
    totals = Counter()
    fetched = Counter()
    processed = Counter()
    feeds = state["feeds"]
    posted = dict(plugin.get_data("posted") or {})
    history = list(plugin.get_data("history") or [])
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
                logger.warning(f"{plugin.plugin_name} {SOURCES[source]}：{recent_errors[source]}")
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
            logger.warning(f"{plugin.plugin_name} {SOURCES[source]}：{errors[source]}")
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
    plugin.save_data(state_key, state)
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
        record = {}
        result = review_candidate(gateway, candidate, cfg, cancel, posted, today, logger, record)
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
            plugin.save_data("posted", posted)
            history.insert(0, {**record, "source": source, "kind": candidate.kind,
                               "time": now.strftime("%Y-%m-%d %H:%M:%S")})
            del history[100:]
            plugin.save_data("history", history)

    if cancel.is_set():
        return
    plugin.save_data(state_key, state)
    status = {}
    for source in cfg["sources"]:
        feed = feeds[source]
        detail = f"存量读取 {fetched[source]} 条，核验 {processed[source]} 条，"
        detail += f"新剧待核验 {len(feed['recent']['pending'])} 条，存量待核验 {len(feed['pending'])} 条"
        status[source] = "；".join(filter(None, (detail, recent_errors.get(source), errors.get(source))))
    years = "、".join(f"{KINDS[kind]} {cfg['first_year']}–{end_by_kind[kind]}" for kind in active_kinds)
    summary = f"{now:%Y-%m-%d %H:%M:%S %Z} · {years} · {'预览' if preview else '订阅'} · "
    summary += "，".join(f"{key} {count} 条" for key, count in totals.items() if count) or "本轮无候选"
    plugin.save_data("last_run", {"summary": summary, "sources": status, "items": items})
    logger.info(f"{plugin.plugin_name}：{summary}")
