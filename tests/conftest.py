"""Import each plugin as MoviePilot does, using isolated host test doubles."""

import copy
from datetime import timezone
import importlib
from enum import Enum
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "app.plugins.domesticsubscribe"


class MediaType(Enum):
    MOVIE = "电影"
    TV = "电视剧"


class MediaSource(Enum):
    TMDB = "themoviedb"
    Douban = "douban"


class MetaInfo:
    def __init__(self, title):
        self.name = title
        self.type = None
        self.year = None
        self.begin_season = None


class PluginBase:
    def __init__(self):
        self.store = {}

    def save_data(self, name, value):
        self.store[name] = copy.deepcopy(value)

    def get_data(self, name):
        return copy.deepcopy(self.store.get(name))

    def update_config(self, config):
        self.saved_config = copy.deepcopy(config)


class CronTrigger:
    @staticmethod
    def from_crontab(cron, timezone):
        if len(cron.split()) != 5:
            raise ValueError("invalid cron")
        return cron, timezone


def module(name, **fields):
    obj = ModuleType(name)
    obj.__dict__.update(fields)
    return obj


def normalize_identity(*, media):
    return media.media_source, str(media.media_id) if media.media_id else None


@pytest.fixture
def host_env(request, monkeypatch):
    generation = request.node.path.parent.parent.name
    assert generation in ("v2", "v3")
    settings = SimpleNamespace(TZ="Asia/Shanghai", RECOGNIZE_SOURCE="themoviedb")
    logger = Mock()
    once = SimpleNamespace(add_plugin_once_job=Mock(return_value=True), remove_plugin_once_job=Mock())
    background = Mock()
    background.return_value.timezone = timezone.utc
    paths = {"__path__": [str(ROOT / f"plugins.{generation}")], "_PluginBase": PluginBase}
    for name, attrs in {
        "apscheduler": {},
        "apscheduler.triggers": {},
        "apscheduler.triggers.cron": {"CronTrigger": CronTrigger},
        "apscheduler.schedulers": {},
        "apscheduler.schedulers.background": {"BackgroundScheduler": background},
        "app": {},
        "app.chain": {},
        "app.chain.download": {"DownloadChain": Mock},
        "app.chain.media": {"MediaChain": Mock},
        "app.chain.subscribe": {"SubscribeChain": Mock},
        "app.core": {},
        "app.core.config": {"settings": settings},
        "app.core.metainfo": {"MetaInfo": MetaInfo},
        "app.log": {"logger": logger},
        "app.plugins": paths,
        "app.schemas": {"MediaSource": MediaSource, "MediaType": MediaType},
        "app.sdk": {"scheduler": once},
        "app.sdk.config": {"settings": settings},
        "app.sdk.logging": {"logger": logger},
        "app.sdk.media": {"MetaInfo": MetaInfo, "resolve_media_identity": normalize_identity},
        "app.sdk.plugin": {"_PluginBase": PluginBase},
    }.items():
        if generation == "v2" and name.startswith("app.sdk"):
            continue
        if generation == "v3" and (name.startswith("app.core") or name == "app.log"):
            continue
        monkeypatch.setitem(sys.modules, name, module(name, **attrs))

    entry = importlib.import_module(PREFIX)
    try:
        yield SimpleNamespace(
            entry=entry, settings=settings, logger=logger, once=once, background=background,
            types=MediaType, sources=MediaSource, meta=MetaInfo,
            host=importlib.import_module(PREFIX+".host"),
            catalogue=importlib.import_module(PREFIX+".catalogue"),
            runner=importlib.import_module(PREFIX+".runner"),
            subscription=importlib.import_module(PREFIX+".subscription"),
            config=importlib.import_module(PREFIX+".config"),
        )
    finally:
        for name in tuple(sys.modules):
            if name == PREFIX or name.startswith(PREFIX + "."):
                del sys.modules[name]


@pytest.fixture
def record(host_env):
    def make(title="新剧", year=2027, *, identity=101, region="CN", **changes):
        values = dict(title=title, year=str(year), type=MediaType.TV,
                      media_source=MediaSource.TMDB, media_id=str(identity), tmdb_id=identity, douban_id=None,
                      original_title=None, original_name=None, en_title=None, hk_title=None,
                      tw_title=None, names=[], genre_ids=[], genres=[], adult=False, season=None,
                      season_years={}, season_info=[], douban_info={}, origin_country=[region],
                      production_countries=[], first_air_date=f"{year}-02-01", release_date=None)
        values.update(changes)
        return SimpleNamespace(**values)
    return make
