from datetime import date, datetime, timezone
from threading import Event
from unittest.mock import Mock


def candidate(host_env, name="新剧", year=2027, identity="201", source="tencent"):
    return host_env.catalogue.Candidate(source, "tv", name, identity, year, year, year)


def test_v3_uses_native_media_identity_and_library_gate(host_env, record):
    media = record()
    mp = host_env.host.MoviePilotMedia()
    mp.subscribe.exists.return_value = False
    mp.download.get_no_exists_info.return_value = True, {}
    assert mp.already_present(media, host_env.meta(media.title))
    assert mp.download.get_no_exists_info.call_args.kwargs["raise_on_query_failure"]
    mp.subscribe.add.return_value = 123, ""
    assert mp.add(media, 1) == (123, "")
    arguments = mp.subscribe.add.call_args.kwargs
    assert arguments["media_source"] == host_env.sources.TMDB
    assert arguments["media_id"] == "101"
    assert "tmdbid" not in arguments


def test_exact_match_and_ambiguous_titles(host_env, record):
    first = record()
    mp = host_env.host.MoviePilotMedia()
    mp.media.search_medias.return_value = [first, record(year=2011, identity=102)]
    mp.media.recognize_media.return_value = first
    resolve = host_env.subscription.resolve_candidate
    assert resolve(mp, candidate(host_env))[3] == 2027
    mp.media.search_medias.return_value = [first, record(identity=102)]
    assert resolve(mp, candidate(host_env)) is None


def test_scope_and_season_premiere(host_env, record):
    subs = host_env.subscription
    assert subs.matches_scope(record(), ("CN",))
    assert not subs.matches_scope(record(region="HK"), ("CN",))
    assert subs.matches_scope(record(region="HK"), ("HK",))
    assert not subs.matches_scope(record(genre_ids=[16]), ("CN",))
    assert not subs.matches_scope(record(genres=[{"name": "纪录片"}]), ("CN",))
    show = record(season_info=[{"season_number": 2, "air_date": "2027-03-04"}])
    assert not subs.has_premiered(show, 2, 2027, date(2027, 3, 3))
    assert subs.has_premiered(show, 2, 2027, date(2027, 3, 4))


def test_preview_premiere_and_confirmed_write(host_env, record, monkeypatch):
    subs = host_env.subscription
    mp = Mock()
    media = record(first_air_date="2027-02-10")
    mp.identity.return_value = "themoviedb", "101"
    mp.already_present.return_value = False
    mp.add.return_value = 78, ""
    monkeypatch.setattr(subs, "resolve_candidate", lambda *_: (media, host_env.meta(media.title), 1, 2027))
    entry = candidate(host_env)
    cfg = dict(host_env.config.DEFAULTS, preview=False)
    output = {}
    assert subs.review_candidate(mp, entry, cfg, Event(), {}, date(2027, 2, 9),
                                 host_env.logger, output) == "待播或播出日期待确认"
    cfg["preview"] = True
    assert subs.review_candidate(mp, entry, cfg, Event(), {}, date(2027, 2, 10),
                                 host_env.logger, output) == "符合订阅条件"
    mp.add.assert_not_called()
    cfg["preview"] = False
    posted = {}
    assert subs.review_candidate(mp, entry, cfg, Event(), posted, date(2027, 2, 10),
                                 host_env.logger, output) == "新增"
    assert output == {"title": "新剧", "year": 2027, "season": 1, "subscription_id": 78}
    assert subs.review_candidate(mp, entry, cfg, Event(), posted, date(2027, 2, 10),
                                 host_env.logger, {}) == "已入库或已订阅"
    mp.add.assert_called_once_with(media, 1)


def test_new_show_priority_history_and_failed_feed(host_env, record, monkeypatch):
    runner = host_env.runner
    cfg = dict(host_env.config.DEFAULTS, sources=("douban", "tencent"), kinds=("tv",), regions=("CN",),
               preview=False, add_limit=1)
    plugin = host_env.entry.DomesticSubscribe()
    latest = candidate(host_env)
    old = candidate(host_env, "黎明之前", 2010, "202")
    current, older = record(), record("黎明之前", 2010, identity=102)
    gateway = Mock(timezone="Asia/Shanghai", sources=("themoviedb",))
    clock = datetime(2027, 2, 2, tzinfo=timezone.utc)
    catalog = Mock()
    def fetch(job, *_):
        if job.source == "douban":
            raise TimeoutError("offline")
        return ([latest] if job.latest else [old], False, None)

    catalog.fetch.side_effect = fetch
    monkeypatch.setattr(runner, "Catalogue", Mock(return_value=catalog))
    monkeypatch.setattr(runner, "current_time", Mock(return_value=clock))
    gateway.search.side_effect = lambda meta, _: [current if meta.name == "新剧" else older]
    gateway.catalogue_identity.return_value = None
    gateway.lookup.side_effect = lambda meta, *_: current if meta.name == "新剧" else older
    gateway.new_meta = host_env.meta
    gateway.identity.side_effect = lambda media: ("themoviedb", media.media_id)
    gateway.already_present.return_value = False
    gateway.add.side_effect = [(901, ""), (902, "")]
    cancel = Event()
    runner.run_batch(plugin, cfg, cancel, gateway, host_env.logger)
    assert plugin.get_data("history")[0]["title"] == current.title
    assert "读取失败" in plugin.get_data("last_run")["sources"]["douban"]
    runner.run_batch(plugin, cfg, cancel, gateway, host_env.logger)
    assert [item["title"] for item in plugin.get_data("history")] == [older.title, current.title]
    assert "2010–2027" in plugin.get_data("last_run")["summary"]
    assert sum(call.args[0].latest for call in catalog.fetch.call_args_list) == 4
    assert gateway.add.call_count == 2
    assert "最近新增的订阅" in str(plugin.get_page())


def test_v3_schedule_registration_and_upgrade_migration(host_env):
    plugin = host_env.entry.DomesticSubscribe()
    plugin.init_plugin({"first_year": 1980, "last_year": "2009", "enabled": True, "onlyonce": True})
    assert plugin.saved_config["first_year"] == 2010
    assert plugin.saved_config["last_year"] == ""
    assert not plugin.saved_config["onlyonce"]
    service, = plugin.get_service()
    once = host_env.once.add_plugin_once_job
    assert once.call_args.args[2].__self__ is plugin
    assert once.call_args.kwargs["func_kwargs"]["cancel"] is service["kwargs"]["cancel"]
    plugin.stop_service()
    assert service["kwargs"]["cancel"].is_set()
