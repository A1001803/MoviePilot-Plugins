"""MoviePilot V3 的识别、订阅和一次性调度入口。"""

from app.chain.download import DownloadChain
from app.chain.media import MediaChain
from app.chain.subscribe import SubscribeChain
from app.schemas import MediaSource
from app.sdk import scheduler
from app.sdk.config import settings
from app.sdk.logging import logger
from app.sdk.media import MetaInfo, resolve_media_identity
from app.sdk.plugin import _PluginBase

ONE_SHOT_ID = "refresh_once"


class MoviePilotMedia:
    sources = (MediaSource.TMDB.value, MediaSource.Douban.value)
    new_meta = staticmethod(MetaInfo)

    def __init__(self):
        self.media = MediaChain()
        self.download = DownloadChain()
        self.subscribe = SubscribeChain()
        self.timezone = settings.TZ

    @staticmethod
    def catalogue_identity(candidate, source, _mtype):
        return candidate.douban_id if source == MediaSource.Douban.value else None

    @staticmethod
    def identity(media):
        source, media_id = resolve_media_identity(media=media)
        return (source.value, media_id) if source else (None, None)

    def search(self, meta, source):
        return self.media.search_medias(meta=meta, media_source=MediaSource(source)) or []

    def lookup(self, meta, mtype, source, media_id):
        return self.media.recognize_media(
            meta=meta, mtype=mtype, media_source=MediaSource(source), media_id=media_id,
        )

    def already_present(self, media, meta):
        if self.subscribe.exists(mediainfo=media, meta=meta):
            return True
        present, _ = self.download.get_no_exists_info(
            meta=meta, mediainfo=media, raise_on_query_failure=True,
        )
        return present

    def add(self, media, season):
        source, identity = self.identity(media)
        return self.subscribe.add(
            title=media.title, year=media.year, mtype=media.type, season=season,
            media_source=MediaSource(source), media_id=identity, username="国产影视自动订阅",
            message=False, exist_ok=False,
        )


class OneShot:
    """一次性运行交给 V3 的宿主调度器。"""

    def __init__(self, plugin):
        self.plugin = plugin

    def start(self, callback, cancel):
        return scheduler.add_plugin_once_job(
            self.plugin.__class__.__name__, ONE_SHOT_ID, callback, self.plugin.plugin_name, delay_seconds=3,
            func_kwargs={"cancel": cancel},
        )

    def stop(self):
        scheduler.remove_plugin_once_job(self.plugin.__class__.__name__, ONE_SHOT_ID)
