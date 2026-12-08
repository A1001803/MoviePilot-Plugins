"""MoviePilot V2.12 的识别、订阅和一次性调度入口。"""

from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from app.chain.download import DownloadChain
from app.chain.media import MediaChain
from app.chain.subscribe import SubscribeChain
from app.core.config import settings
from app.core.metainfo import MetaInfo
from app.log import logger
from app.plugins import _PluginBase

TMDB = "themoviedb"
DOUBAN = "douban"


def positive_id(value):
    raw = str(value or "").strip()
    return raw if raw.isdigit() and int(raw) > 0 else None


class MoviePilotMedia:
    new_meta = staticmethod(MetaInfo)

    def __init__(self):
        self.media = MediaChain()
        self.download = DownloadChain()
        self.subscribe = SubscribeChain()
        self.timezone = settings.TZ
        self.source = TMDB if settings.RECOGNIZE_SOURCE == TMDB else DOUBAN
        self.sources = (self.source,)

    def catalogue_identity(self, candidate, source, mtype):
        if not candidate.douban_id:
            return None
        if source == DOUBAN:
            return positive_id(candidate.douban_id)
        mapped = self.media.get_tmdbinfo_by_doubanid(doubanid=candidate.douban_id, mtype=mtype)
        return positive_id((mapped or {}).get("id"))

    def identity(self, media):
        attribute = "tmdb_id" if self.source == TMDB else "douban_id"
        value = positive_id(getattr(media, attribute, None))
        return (self.source, value) if value else (None, None)

    def search(self, meta, _source):
        return self.media.search_medias(meta=meta) or []

    def lookup(self, meta, mtype, source, media_id):
        ids = {"tmdbid": int(media_id)} if source == TMDB else {"doubanid": media_id}
        return self.media.recognize_media(meta=meta, mtype=mtype, **ids)

    def already_present(self, media, meta):
        if self.subscribe.exists(mediainfo=media, meta=meta):
            return True
        present, _ = self.download.get_no_exists_info(meta=meta, mediainfo=media)
        return present

    def add(self, media, season):
        source, identity = self.identity(media)
        if not identity:
            return None, "媒体缺少当前识别源的有效 ID"
        ids = {"tmdbid": int(identity)} if source == TMDB else {"doubanid": identity}
        return self.subscribe.add(
            title=media.title, year=media.year, mtype=media.type, season=season,
            username="国产影视自动订阅", message=False, exist_ok=False, **ids,
        )


class OneShot:
    """V2 通过 APScheduler 安排一次性执行，并在插件停止时销毁。"""

    def __init__(self, _plugin):
        self.scheduler = None

    def start(self, callback, cancel):
        self.stop()
        job_scheduler = BackgroundScheduler(timezone=settings.TZ)
        job_scheduler.add_job(
            callback, trigger="date", run_date=datetime.now(job_scheduler.timezone) + timedelta(seconds=3),
            kwargs={"cancel": cancel},
        )
        job_scheduler.start()
        self.scheduler = job_scheduler
        return True

    def stop(self):
        job_scheduler, self.scheduler = self.scheduler, None
        if job_scheduler and job_scheduler.running:
            job_scheduler.shutdown(wait=False)
