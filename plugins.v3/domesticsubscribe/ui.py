"""MoviePilot 配置表单和运行详情。"""

from .catalogue import KINDS, SOURCES
from .config import DEFAULTS


def form():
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


def page(report, history):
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
        {"component": "VList", "content": [
            {"component": "VListSubheader", "text": "最近新增的订阅"},
            *[
                {"component": "VListItem", "props": {
                    "title": str(entry["title"]),
                    "subtitle": (
                        f"{entry['year']} · {KINDS[entry['kind']]} · {SOURCES[entry['source']]} · {entry['time']}"
                    ),
                }}
                for entry in history[:30]
            ],
        ]},
    ]
