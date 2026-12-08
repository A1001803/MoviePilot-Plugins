def test_v2_tmdb_and_douban_use_the_configured_id_contract(host_env, record):
    candidate = host_env.catalogue.Candidate("douban", "tv", "新剧", "55", 2027, 2027, 2027, "55")
    media = record(douban_id="55")
    for source, field, identity in [("themoviedb", "tmdbid", 101), ("douban", "doubanid", "55")]:
        host_env.settings.RECOGNIZE_SOURCE = source
        mp = host_env.host.MoviePilotMedia()
        mp.media.get_tmdbinfo_by_doubanid.return_value = {"id": 101}
        mp.media.recognize_media.return_value = media
        mp.subscribe.add.return_value = 22, ""
        mp.subscribe.exists.return_value = False
        mp.download.get_no_exists_info.return_value = False, {}
        assert mp.sources == (source,)
        assert mp.catalogue_identity(candidate, source, media.type) == str(identity)
        result = host_env.subscription.resolve_candidate(mp, candidate)
        assert result[0] is media
        assert mp.media.recognize_media.call_args.kwargs[field] == identity
        assert not mp.already_present(media, result[1])
        assert "raise_on_query_failure" not in mp.download.get_no_exists_info.call_args.kwargs
        assert mp.add(media, 1) == (22, "")
        assert mp.subscribe.add.call_args.kwargs[field] == identity
        assert "media_source" not in mp.subscribe.add.call_args.kwargs


def test_v2_single_run_consumes_flag_and_can_be_cancelled(host_env):
    plugin = host_env.entry.DomesticSubscribe()
    plugin.init_plugin({"onlyonce": True})
    assert not plugin.saved_config["onlyonce"]
    assert not plugin.get_state()
    assert plugin.get_service() == []
    scheduler = host_env.background.return_value
    event = scheduler.add_job.call_args.kwargs["kwargs"]["cancel"]
    assert not event.is_set()
    plugin.stop_service()
    assert event.is_set()
    scheduler.shutdown.assert_called_once_with(wait=False)
