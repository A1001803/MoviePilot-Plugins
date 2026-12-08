"""国产影视自动订阅的 MoviePilot 插件入口。"""

from threading import Event, Lock

from apscheduler.triggers.cron import CronTrigger

from .config import DEFAULTS, migrate_settings, read_config
from .host import MoviePilotMedia, OneShot, _PluginBase, logger, settings
from .runner import run_batch
from .ui import form, page


class DomesticSubscribe(_PluginBase):
    plugin_name = "国产影视自动订阅"
    plugin_desc = "回补 2010 年以来的国产电影和电视剧，优先订阅新播出剧集。"
    plugin_icon = "domesticsubscribe.png"
    plugin_version = "2.0.1"
    plugin_author = "DomesticSubscribe Contributors"
    author_url = "https://github.com/A1001803/MoviePilot-Plugins"
    plugin_config_prefix = "domesticsubscribe_"
    plugin_order = 30
    auth_level = 1

    def __init__(self):
        super().__init__()
        self._config = dict(DEFAULTS)
        self._run_lock = Lock()
        self._cancel = Event()
        self._once = OneShot(self)

    def init_plugin(self, config=None):
        """保存配置时撤销旧任务，按需安排一次性运行。"""
        self.stop_service()
        cancel = self._cancel = Event()
        self._config, changed = migrate_settings(config)
        if self._config["onlyonce"]:
            try:
                read_config(self._config)
                if self._once.start(self._refresh, cancel):
                    self._config["onlyonce"] = False
                    changed = True
                else:
                    self._record_error("一次性任务尚未注册，请重新保存插件配置。")
            except ValueError as error:
                self._config["onlyonce"] = False
                changed = True
                self._record_error(f"配置错误：{error}")
        if changed:
            self.update_config(self._config)

    def get_state(self):
        return bool(self._config["enabled"])

    def get_service(self):
        """通过宿主定时任务入口登记固定周期。"""
        if not self.get_state():
            return []
        try:
            read_config(self._config)
            trigger = CronTrigger.from_crontab(self._config["cron"], timezone=settings.TZ)
        except (ValueError, AttributeError, TypeError) as error:
            self._record_error(f"定时配置错误：{error}")
            return []
        cancel = self._cancel
        return [{"id": f"{self.__class__.__name__}.refresh", "name": self.plugin_name,
                 "trigger": trigger, "func": self._refresh, "kwargs": {"cancel": cancel}}]

    def stop_service(self):
        self._cancel.set()
        self._once.stop()

    def get_api(self):
        return []

    def get_form(self):
        return form()

    def get_page(self):
        return page(self.get_data("last_run") or {}, self.get_data("history") or [])

    def _record_error(self, message):
        logger.warning(f"{self.plugin_name}：{message}")
        self.save_data("last_run", {"summary": message, "sources": {}, "items": []})

    def _refresh(self, cancel):
        if cancel.is_set() or not self._run_lock.acquire(blocking=False):
            return
        try:
            cfg = read_config(self._config)
            if not cancel.is_set():
                run_batch(self, cfg, cancel, MoviePilotMedia(), logger)
        except Exception as error:
            logger.exception(f"{self.plugin_name}：执行失败")
            if not cancel.is_set():
                self._record_error(f"运行失败：{error}")
        finally:
            self._run_lock.release()
