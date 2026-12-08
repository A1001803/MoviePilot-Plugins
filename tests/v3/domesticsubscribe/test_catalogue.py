from datetime import date
import json
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("source", ["douban", "maoyan", "youku", "iqiyi", "tencent"])
def test_year_plans_keep_movie_cutoff_and_roll_tv(host_env, source):
    source_api = host_env.catalogue
    jobs = source_api.build_jobs(source, ("movie", "tv"), ("CN",), 2010, 2027, movie_high=2026)
    for kind, last in (("movie", 2026), ("tv", 2027)):
        relevant = [job for job in jobs if job.kind == kind and job.filter_value != "top100"]
        assert all(2010 <= job.low <= job.high <= last for job in relevant)
        assert all(any(job.low <= year <= job.high for job in relevant) for year in range(2010, last + 1))
    recent = source_api.recent_tv_jobs(source, ("tv",), ("CN",), 2010, 2027, date(2027, 1, 2))
    assert [job.low for job in recent] == [2027, 2026]
    assert all(job.latest for job in recent)


def test_douban_paging_and_maoyan_crosscheck(host_env):
    cat = host_env.catalogue
    seed = {"data": [{"id": "54", "title": "黎明之前"}]}
    hits = {"movies": {"list": [
        {"id": 1, "nm": "黎明之前", "movieTypeDesc": "电影", "rt": "2010-01-01", "src": "中国大陆"},
        {"id": 2, "nm": "黎明之前", "movieTypeDesc": "电视剧", "rt": "2010-09-12", "src": "中国大陆"},
        {"id": 3, "nm": "黎明之前", "movieTypeDesc": "电视剧", "rt": "2011-09-12", "src": "中国大陆"},
        {"id": 4, "nm": "黎明之前", "movieTypeDesc": "电视剧", "rt": "2010-09-12", "src": "日本"},
    ]}}
    request = Mock(side_effect=[seed, hits])
    rows, _, _ = cat.Catalogue(request).fetch(cat.Job("maoyan", "tv", "CN", 2010, 2010), 2)
    assert request.call_args_list[0].kwargs["params"]["start"] == 20
    assert [(row.native_id, row.douban_id) for row in rows] == [("2", "54")]


def test_douban_keeps_unrated_premieres_in_latest_scan(host_env):
    cat = host_env.catalogue
    request = Mock(side_effect=[{"data": [{"id": "1", "title": "新开播"}]},
                                {"data": [{"id": "2", "title": "最近开播"}]}])
    rows, _, _ = cat.Catalogue(request).fetch(cat.Job("douban", "tv", "CN", 2027, 2027, latest=True))
    assert [row.native_id for row in rows] == ["2", "1"]
    assert [call.kwargs["params"]["sort"] for call in request.call_args_list] == ["U", "R"]


def test_maoyan_classic_catalogue_is_parsed_as_data(host_env):
    cat = host_env.catalogue
    raw = 'var AppData = {"data":{"movies":[{"id":1,"nm":"让子弹飞","rt":"2010-12-16"}]}};'
    rows, more, _ = cat.Catalogue(Mock(return_value=raw)).fetch(
        cat.Job("maoyan", "movie", "CN", 2010, 2026, "top100")
    )
    assert not more
    assert rows[0].year == 2010


def test_youku_uses_session_and_limits_native_links(host_env):
    cat = host_env.catalogue
    result = {"success": True, "data": {"filterData": {"hasMore": True, "session": {"index": 1},
        "listData": [
            {"title": "人在囧途", "videoLink": "//v.youku.com/v_nextstage/id_2.html?s=2"},
            {"title": "无效", "videoLink": "//example.com/show?s=3"},
        ]}}}
    request = Mock(return_value=result)
    rows, more, session = cat.Catalogue(request).fetch(
        cat.Job("youku", "movie", "CN", 2010, 2010, "2010"), 2, {"index": 0}
    )
    assert [row.native_id for row in rows] == ["2"]
    assert json.loads(request.call_args.kwargs["params"]["session"]) == {"index": 0}
    assert more and session == {"index": 1}


def test_iqiyi_excludes_foreign_movies_and_episodes(host_env):
    cat = host_env.catalogue
    payload = {"code": "0", "has_next": 1, "data": [
        {"title": "华语电影", "entity_id": 51, "date": {"year": 2010}, "tag": "动作;中国大陆"},
        {"title": "外国电影", "entity_id": 52, "date": {"year": 2010}, "tag": "美国"},
        {"title": "纪录片", "entity_id": 53, "date": {"year": 2010}, "tag": "纪录片;中国大陆"},
        {"title": "片段", "entity_id": 54, "date": {"year": 2010}, "tag": "中国大陆", "is_episode": True},
    ]}
    rows, more, _ = cat.Catalogue(Mock(return_value=payload)).fetch(
        cat.Job("iqiyi", "movie", "CN", 2010, 2010, "2010")
    )
    assert [row.native_id for row in rows] == ["51"]
    assert more


def test_tencent_applies_year_filter_and_cursor(host_env):
    cat = host_env.catalogue
    items = [{"item_type": "2", "item_params": {"title": "黎明之前", "year": "2010", "cid": "8"}},
             {"item_type": "2", "item_params": {"title": "越界", "year": "2009", "cid": "9"}}]
    payload = {"ret": 0, "data": {"has_next_page": True, "next_page_context": {"page_index": "3"},
        "module_list_datas": [{"module_datas": [{"item_data_lists": {"item_datas": items}}]}]}}
    request = Mock(return_value=payload)
    rows, more, session = cat.Catalogue(request).fetch(
        cat.Job("tencent", "tv", "CN", 2010, 2010, "8"), 2, {"page_index": "2"}
    )
    body = request.call_args.kwargs["body"]
    assert "iyear=8" in body["page_params"]["filter_params"]
    assert body["page_context"] == {"page_index": "2"}
    assert [row.year for row in rows] == [2010]
    assert more and session == {"page_index": "3"}
