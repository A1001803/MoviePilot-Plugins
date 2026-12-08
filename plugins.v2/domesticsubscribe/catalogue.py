"""Public catalogue adapters. They return metadata only."""

import json
import re
import secrets
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

SOURCES = {"douban": "豆瓣", "maoyan": "猫眼", "youku": "优酷", "iqiyi": "爱奇艺", "tencent": "腾讯视频"}
REGIONS = {
    "CN": ("中国大陆", "中国大陆", "中国内地"),
    "HK": ("中国香港", "中国香港", "中国香港"),
    "TW": ("中国台湾", "中国台湾", "中国台湾"),
}
KINDS = {"movie": "电影", "tv": "电视剧"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36")
QQ_ENDPOINT = ("https://pbaccess.video.qq.com/trpc.universal_backend_service."
               "page_server_rpc.PageServer/GetPageData")
QQ_PARAMS = {"video_appid": "1000005", "vplatform": "2", "vversion_name": "8.9.10",
             "new_mark_label_enabled": "1"}
YOUKU_ENDPOINT = "https://www.youku.com/category/data"
IQIYI_ENDPOINT = "https://mesh.if.iqiyi.com/portal/videolib/data"
EXCLUDED = {"Documentary", "Animation", "Reality", "Talk Show", "纪录", "纪录片", "动画",
            "动漫", "真人秀", "综艺", "脱口秀", "短片", "短剧", "漫剧"}


def year_of(value):
    match = re.match(r"^\s*((?:18|19|20|21)\d{2})(?!\d)", str(value or ""))
    return int(match[1]) if match else None


def title_key(title):
    text = unicodedata.normalize("NFKC", str(title or "")).casefold()
    return "".join(c for c in text if c.isalnum())


def labels(value):
    if isinstance(value, str):
        return [part.strip() for part in re.split(r"[,，;/／、|]", value) if part.strip()]
    return value if isinstance(value, (list, tuple, set)) else []


def excluded(value):
    return any(isinstance(label, str) and label in EXCLUDED for label in labels(value))


@dataclass(frozen=True)
class Job:
    source: str
    kind: str
    region: str
    low: int
    high: int
    filter_value: str = ""
    latest: bool = False

    @property
    def key(self):
        return "/".join(map(str, (self.source, self.kind, self.region, self.low,
                                 self.high, self.filter_value)))


@dataclass(frozen=True)
class Candidate:
    source: str
    kind: str
    title: str
    native_id: str
    year: int | None
    low: int
    high: int
    douban_id: str = ""

    @property
    def key(self):
        return self.source, self.kind, self.native_id


def public_request(url, *, params=None, body=None, referer=None, html=False):
    headers = {"User-Agent": UA, "Accept": "text/html" if html else "application/json, text/plain, */*"}
    if referer:
        headers.update(Referer=referer + "/", Origin=referer)
    if body is not None:
        headers["Content-Type"] = "application/json"
    url = url + "?" + urlencode(params) if params else url
    content = json.dumps(body).encode() if body is not None else None
    with urlopen(Request(url, data=content, headers=headers), timeout=12) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("响应超过 2 MB")
    return data.decode("utf-8") if html else json.loads(data)


def decade_ranges(low, high):
    return [(year, year + 9, f"{year}-{year + 9}")
            for year in range(high // 10 * 10, low // 10 * 10 - 1, -10)]


def year_buckets(source, kind, low, high):
    if source in ("douban", "maoyan"):
        return [(year, year, str(year)) for year in range(high, low - 1, -1)]
    if source == "iqiyi":
        modern = [(year, year, str(year)) for year in range(high, max(2009, low - 1), -1)]
        older = decade_ranges(max(low, 1950), min(high, 2009)) if low <= 2009 and high >= 1950 else []
        return modern + older + [(1880, 1949, "1919-1949")]
    if source == "youku":
        modern = [(year, year, str(year)) for year in range(high, max(2009, low - 1), -1)]
        if kind == "tv":
            return modern + [(1880, 2009, "-2010")]
        return modern + [(2000, 2009, "2000-2009"),
                         (1990, 1999, "1990-1999"), (1980, 1989, "1980-1989"),
                         (1970, 1979, "1970-1979"), (1880, 1969, "-1969")]
    if kind == "tv":
        modern = [(year, year, str(year)) for year in range(high, 2024, -1)]
        return modern + [(2024, 2024, "2"), (2023, 2023, "3"),
                (2022, 2022, "4"), (2021, 2021, "5"), (2016, 2020, "6"),
                (2011, 2015, "7"), (2000, 2010, "8"), (1880, 1999, "9")]
    modern = [(year, year, str(year)) for year in range(high, 2019, -1)]
    return modern + [(2019, 2019, "20"), (2018, 2018, "2018"),
            (2017, 2017, "1"), (2016, 2016, "2"), (2015, 2015, "3"),
            (2014, 2014, "4"), (2011, 2013, "5"), (2006, 2010, "6"), (2000, 2005, "7"),
            (1990, 1999, "8"), (1980, 1989, "9"), (1880, 1979, "10")]


def build_jobs(source, kinds, regions, low, high, movie_high=None):
    per_kind = []
    for kind in kinds:
        end = movie_high if kind == "movie" and movie_high is not None else high
        if end < low:
            continue
        jobs = [Job(source, kind, region, max(low, first), min(end, last), value)
                for first, last, value in year_buckets(source, kind, low, end)
                if first <= end and last >= low for region in regions]
        if source == "maoyan" and kind == "movie":
            jobs.insert(0, Job(source, kind, ",".join(regions), low, end, "top100"))
        per_kind.append(jobs)
    return [jobs[i] for i in range(max(map(len, per_kind), default=0))
            for jobs in per_kind if i < len(jobs)]


def recent_tv_jobs(source, kinds, regions, first_year, last_year, today):
    if "tv" not in kinds:
        return []
    # In January, keep checking shows that premiered around the year boundary.
    earliest = today.year - (today.month == 1)
    return [Job(source, "tv", region, year, year, str(year), latest=True)
            for year in range(min(last_year, today.year), max(first_year, earliest) - 1, -1)
            for region in regions]


def rows_at(value, field):
    rows = value.get(field) if isinstance(value, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"片库响应缺少 {field}")
    return rows


def candidates(job, rows):
    for item in rows:
        title, identity, year, *extra = item
        if not isinstance(title, str) or not title.strip() or not identity:
            continue
        margin = 1 if job.source == "iqiyi" else 0
        if year is not None and not job.low - margin <= year <= job.high + margin:
            continue
        yield Candidate(job.source, job.kind, title.strip(), str(identity), year,
                        job.low, job.high, str(extra[0]) if extra else "")


def tencent_rows(data):
    for module_list in rows_at(data, "module_list_datas"):
        for module in module_list.get("module_datas") or []:
            for item in (module.get("item_data_lists") or {}).get("item_datas") or []:
                if str(item.get("item_type")) == "2" and isinstance(item.get("item_params"), dict):
                    yield item["item_params"]


class Catalogue:
    def __init__(self, request=public_request, cancelled=lambda: False):
        self.request = request
        self.cancelled = cancelled
        self.douban_pages = {}
        self.device = secrets.token_hex(16)

    def fetch(self, job, page=1, cursor=None):
        return getattr(self, "_" + job.source)(job, page, cursor)

    def _douban(self, job, page, cursor):
        tag = KINDS[job.kind]
        country = REGIONS[job.region][0]
        def read(sort, rating):
            key = (tag, country, job.low, job.high, page, sort, rating)
            if key not in self.douban_pages:
                data = self.request(
                    "https://movie.douban.com/j/new_search_subjects",
                    params={"sort": sort, "range": rating, "tags": tag, "countries": country,
                            "start": (page - 1) * 20, "year_range": f"{job.low},{job.high}"},
                    referer="https://movie.douban.com",
                )
                self.douban_pages[key] = rows_at(data, "data")
            return self.douban_pages[key]

        raw = read("U", "0,10")
        if job.latest:
            # Mix recent rated titles with the general list, which also includes unrated premieres.
            try:
                ranked = read("R", "1,10")
            except (OSError, ValueError):
                ranked = []
            merged = {}
            for index in range(max(len(ranked), len(raw))):
                for item in ranked[index:index + 1] + raw[index:index + 1]:
                    if isinstance(item, dict) and item.get("id"):
                        merged.setdefault(str(item["id"]), item)
            raw = list(merged.values())
        rows = ((r.get("title"), r.get("id"), job.low, r.get("id"))
                for r in raw if isinstance(r, dict) and str(r.get("id", "")).isdigit())
        return list(candidates(job, rows)), len(raw) >= 20, None

    def _maoyan(self, job, page, cursor):
        if job.filter_value == "top100":
            html = self.request("https://m.maoyan.com/asgard/board/4", html=True)
            match = re.search(r"\bvar\s+AppData\s*=\s*", html)
            if not match:
                raise ValueError("猫眼经典榜未返回榜单数据")
            body = json.JSONDecoder().raw_decode(html[match.end():])[0]
            raw = rows_at(body.get("data"), "movies")
            rows = ((r.get("nm"), r.get("id"), year_of(r.get("rt")))
                    for r in raw if isinstance(r, dict) and year_of(r.get("rt")))
            return list(candidates(job, rows)), False, None

        seeds, more, _ = self._douban(job, page, None)
        # Resuming a seed page keeps the number of searches per run bounded.
        offset = int(cursor or 0)
        picked = []
        types = {"电视剧", "网络剧", "网剧"} if job.kind == "tv" else {"电影", "网络电影"}
        batch = seeds[offset:offset + 5]
        failures = []
        for seed in batch:
            if self.cancelled():
                break
            try:
                data = self.request(
                    "https://m.maoyan.com/ajax/search",
                    params={"kw": seed.title, "cityId": 1, "stype": -1},
                    referer="https://m.maoyan.com",
                )
                raw = rows_at(data.get("movies"), "list") if "movies" in data else []
            except (OSError, ValueError, TypeError, AttributeError) as error:
                failures.append(error)
                continue
            hits = {r["id"]: r for r in raw if isinstance(r, dict) and r.get("id")
                    and title_key(r.get("nm")) == title_key(seed.title)
                    and r.get("movieTypeDesc") in types and year_of(r.get("rt")) == seed.year
                    and REGIONS[job.region][1] in labels(r.get("src")) and not excluded(r.get("cat"))}
            if len(hits) == 1:
                hit = next(iter(hits.values()))
                picked.append((hit["nm"], hit["id"], seed.year, seed.douban_id))
        if batch and len(failures) == len(batch):
            raise ValueError(f"猫眼片名查询失败：{failures[0]}")
        offset += len(batch)
        return list(candidates(job, picked)), more or offset < len(seeds), (
            offset if offset < len(seeds) else None
        )

    def _youku(self, job, page, cursor):
        filters = {"type": KINDS[job.kind], "mainArea": REGIONS[job.region][2],
                   "year": job.filter_value}
        if job.latest:
            filters["sort"] = "1"
        params = {"pageNo": page, "params": json.dumps(filters, ensure_ascii=False, separators=(",", ":"))}
        if cursor:
            params["session"] = json.dumps(cursor, ensure_ascii=False, separators=(",", ":"))
        else:
            params["optionRefresh"] = 1
        payload = self.request(YOUKU_ENDPOINT, params=params, referer="https://www.youku.com")
        data = (payload.get("data") or {}).get("filterData") if payload.get("success") else None
        if not isinstance(data, dict):
            raise ValueError("优酷片库响应缺少分类数据")
        raw = rows_at(data, "listData")
        rows = []
        for item in raw:
            link = urlsplit(item.get("videoLink") or "")
            if link.hostname not in ("v.youku.com", "www.youku.com"):
                continue
            show_id = parse_qs(link.query).get("s", [None])[0] or link.path
            rows.append((item.get("title"), show_id, year_of(item.get("year"))))
        session = data.get("session")
        return list(candidates(job, rows)), bool(data.get("hasMore") and session), session

    def _iqiyi(self, job, page, cursor):
        params = {"channel_id": 2 if job.kind == "tv" else 1,
                  "mode": 4 if job.latest else 11, "page_id": page,
                  "ret_num": 20, "version": "11.0", "pcv": "", "device": self.device,
                  "device_id": self.device, "uid": "", "passport_id": "",
                  "market_release_date_level": job.filter_value}
        tv_regions = {"CN": "8052642132978633", "HK": "6679334201716133", "TW": "5724756842953133"}
        if job.kind == "tv":
            params["three_category_id_v2"] = tv_regions[job.region]
        payload = self.request(IQIYI_ENDPOINT, params=params, referer="https://www.iqiyi.com")
        if payload.get("code") not in (0, "0", "A00000"):
            raise ValueError(f"爱奇艺片库返回代码 {payload.get('code')}")
        raw = rows_at(payload, "data")
        region_tags = {"CN": {"中国大陆", "中国内地", "内地", "大陆", "中国", "华语"},
                       "HK": {"中国香港", "香港", "港台", "华语"},
                       "TW": {"中国台湾", "台湾", "港台", "华语"}}
        rows = ((r.get("title") or r.get("display_name"), r.get("album_id") or r.get("entity_id"),
                 year_of((r.get("date") or {}).get("year") or r.get("showDate")))
                for r in raw if isinstance(r, dict) and not r.get("is_episode")
                and not excluded(r.get("tag"))
                and (job.kind == "tv" or region_tags[job.region].intersection(labels(r.get("tag")))))
        return list(candidates(job, rows)), payload.get("has_next") in (True, 1, "1"), None

    def _tencent(self, job, page, cursor):
        channel_id = "100173" if job.kind == "movie" else "100113"
        regions = ({"CN": "100024", "HK": "100025", "TW": "100026"} if job.kind == "movie"
                   else {"CN": "0", "HK": "14", "TW": "4"})
        filters = {"iarea": regions[job.region], "sort": "79" if job.latest else "75"}
        if job.filter_value and not job.latest:
            filters["iyear"] = job.filter_value
        body = {"page_params": {"channel_id": channel_id, "page_type": "channel_operation",
                               "page_id": "channel_list_second_page", "filter_params": urlencode(filters)}}
        if cursor:
            body["page_context"] = cursor
        payload = self.request(QQ_ENDPOINT, params=QQ_PARAMS, body=body, referer="https://v.qq.com")
        data = payload.get("data")
        if payload.get("ret") not in (0, "0") or not isinstance(data, dict):
            raise ValueError("腾讯视频片库返回异常")
        raw = tencent_rows(data)
        rows = ((r.get("title"), r.get("cid"), year_of(r.get("year")))
                for r in raw if not excluded(r.get("main_genre")) and year_of(r.get("year")))
        next_cursor = data.get("next_page_context")
        return list(candidates(job, rows)), bool(data.get("has_next_page") and next_cursor), next_cursor
