"""网盘整理：监听 115 生活事件，把落入待整理目录的文件交给 MoviePilot 整理。

实现思路对齐 P115StrmHelper 的「网盘整理」：
  1. 轮询 115 生活事件（move_file / receive_files / folder_rename / upload_file）
  2. 用 p115client 的 get_path 由 parent_id 反查出文件完整路径
  3. 命中待整理目录后，用 iter_files 遍历拿真实元数据构造 FileItem
  4. 调 TransferChain().do_transfer(fileitem=...) 交给 MP2 整理

不依赖 MoviePilot 的目录监控：CD2 移动目录时 115 只刷新父目录 mtime，
子目录 mtime 保持原值，增量快照会整棵跳过旧目录树。
"""
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.log import logger

CURSOR_KEY = "_".join(["pan", "transfer", "cursor"])
PATHS_KEY = "_".join(["pan", "transfer", "paths"])
ENABLED_KEY = "_".join(["pan", "transfer", "enabled"])

TRIGGER_EVENTS = {
    "move_file",
    "receive_files",
    "folder_rename",
    "upload_file",
    "move_image_file",
}

DEFAULT_EXTS = {
    ".mkv", ".mp4", ".ts", ".m2ts", ".iso", ".avi", ".wmv",
    ".flv", ".mov", ".rmvb", ".webm", ".mpg", ".mpeg", ".m4v",
}

# 插件 sqlite（与 cloudsubscribe.db 同目录）
PLUGIN_DB_PATH = "/config/plugins/CloudSubscribe/cloudsubscribe.db"


class PanTransfer:
    """网盘整理：生活事件 -> MP2 整理链。"""

    def __init__(self, plugin, db_path, interval=60):
        self._plugin = plugin
        self._db_path = db_path
        self._interval = max(30, int(interval))
        self._stop = threading.Event()
        self._thread = None
        self._cursor = {"id": 0, "time": 0}
        self._path_cache = {}

    # ---------- 游标 ----------
    def _load_cursor(self):
        try:
            c = sqlite3.connect(self._db_path)
            c.execute(
                "create table if not exists plugin_meta "
                "(key text primary key, value text)"
            )
            row = c.execute(
                "select value from plugin_meta where key=?", (CURSOR_KEY,)
            ).fetchone()
            c.close()
            if row and row[0]:
                d = json.loads(row[0])
                self._cursor = {
                    "id": int(d.get("id") or 0),
                    "time": float(d.get("time") or 0),
                }
                logger.info(
                    "【网盘整理】恢复游标 id=%s time=%s"
                    % (self._cursor["id"], self._cursor["time"])
                )
        except Exception as e:
            logger.debug("【网盘整理】读取游标失败：%s" % e)

    def _save_cursor(self):
        try:
            c = sqlite3.connect(self._db_path)
            c.execute(
                "create table if not exists plugin_meta "
                "(key text primary key, value text)"
            )
            c.execute(
                "insert or replace into plugin_meta(key, value) values(?,?)",
                (CURSOR_KEY, json.dumps(self._cursor)),
            )
            c.commit()
            c.close()
        except Exception as e:
            logger.debug("【网盘整理】保存游标失败：%s" % e)

    # ---------- 配置 ----------
    def _cfg(self):
        try:
            return self._plugin.get_config() or {}
        except Exception:
            return {}

    def _enabled(self):
        return bool(self._cfg().get(ENABLED_KEY))

    def _transfer_roots(self):
        raw = self._cfg().get(PATHS_KEY) or ""
        if isinstance(raw, list):
            items = raw
        else:
            items = str(raw).split("\n")
        roots = []
        for line in items:
            line = str(line).strip()
            if not line:
                continue
            parts = line.split("#")
            p = parts[1] if len(parts) >= 2 else parts[0]
            p = p.strip().rstrip("/")
            if p:
                roots.append(p)
        return roots

    # ---------- 路径反查 ----------
    def _path_by_cid(self, client, cid):
        if not cid or cid == "0":
            return "/"
        if cid in self._path_cache:
            return self._path_cache[cid]
        try:
            from p115client.tool.attr import get_path

            p = get_path(
                client=client,
                attr=int(cid),
                root_id=None,
                ensure_file=False,
                refresh=True,
                app="android",
            )
            if not p:
                return None
            s = p.as_posix() if isinstance(p, Path) else str(p)
            if s.startswith("根目录"):
                s = s[3:]
            self._path_cache[cid] = s
            return s
        except Exception as e:
            logger.debug("【网盘整理】反查目录 %s 失败：%s" % (cid, e))
            return None

    # ---------- 事件 ----------
    def _fetch(self, client):
        try:
            from p115client.tool.life import iter_life_behavior_once
        except Exception as e:
            logger.warning("【网盘整理】缺少 p115client.life：%s" % e)
            return []
        out = []
        try:
            it = iter_life_behavior_once(
                client=client,
                from_id=int(self._cursor.get("id") or 0),
                from_time=float(self._cursor.get("time") or -1),
                cooldown=1,
                app="android",
            )
            for i, ev in enumerate(it):
                out.append(ev)
                if i >= 500:
                    break
        except Exception as e:
            logger.warning("【网盘整理】拉取生活事件失败：%s" % e)
        return out

    # ---------- 解析 FileItem（对齐 P115StrmHelper 的 resolve_file_via_parent_list）----------
    def _resolve_fileitem(self, storage_chain, storage, file_path):
        """不经目标文件全路径查询，改为解析父目录后在子项里按名匹配。

        文件刚移动/转存时，对目标文件做全路径 get_file_item 会失败（挂载层
        缓存尚未刷新），P115StrmHelper 因此改用「父目录 list_files 按名匹配」。

        CD2 根下通常多一层（如 /115open），用 pan_transfer_storage_prefix 映射，
        对应 P115StrmHelper 的 pan_transfer_clouddrive2_config.prefix。
        """
        posix = Path(file_path).as_posix().rstrip("/")
        prefix = str(self._cfg().get("pan_transfer_storage_prefix") or "").strip().rstrip("/")
        if prefix and not posix.startswith(prefix + "/"):
            posix = prefix + posix
        child_name = Path(posix).name
        if not child_name:
            return None

        parent_path = Path(posix).parent
        try:
            parent_item = storage_chain.get_file_item(storage=storage, path=parent_path)
            if not parent_item:
                logger.warning("【网盘整理】无法解析父目录：%s" % parent_path)
                return None
            for child in (storage_chain.list_files(parent_item) or []):
                if (getattr(child, "name", "") or "") == child_name:
                    return child
        except Exception as e:
            logger.warning("【网盘整理】解析文件失败 %s：%s" % (posix, e))
        return None

    # ---------- 提交整理 ----------
    def _submit(self, storage, file_path):
        try:
            from app.chain.storage import StorageChain
            from app.chain.transfer import TransferChain
        except Exception as e:
            logger.warning("【网盘整理】依赖导入失败：%s" % e)
            return False

        fi = self._resolve_fileitem(StorageChain(), storage, file_path)
        if not fi:
            logger.warning("【网盘整理】未能解析到文件项：%s" % file_path)
            return False

        try:
            ok, msg = TransferChain().do_transfer(
                fileitem=fi,
                force=bool(self._cfg().get("pan_transfer_force")),
                manual=True,
                reorganize=bool(self._cfg().get("pan_transfer_reorganize", True)),
            )
            if ok:
                logger.info("【网盘整理】已提交整理：%s" % file_path)
            else:
                logger.warning("【网盘整理】整理失败：%s - %s" % (file_path, msg))
            return bool(ok)
        except Exception as e:
            logger.warning("【网盘整理】提交失败 %s：%s" % (file_path, e))
            return False

    # ---------- 主循环 ----------
    def _tick(self, client, storage):
        if not self._enabled():
            return
        roots = self._transfer_roots()
        if not roots:
            return

        events = self._fetch(client)
        if not events:
            return

        events.sort(
            key=lambda e: (float(e.get("update_time") or 0), int(e.get("id") or 0))
        )

        for ev in events:
            eid = int(ev.get("id") or 0)
            etime = float(ev.get("update_time") or 0)
            if (etime, eid) > (
                float(self._cursor.get("time") or 0),
                int(self._cursor.get("id") or 0),
            ):
                self._cursor = {"id": eid, "time": etime}

            if ev.get("event_name") not in TRIGGER_EVENTS:
                continue
            fname = str(ev.get("file_name") or "")
            if not fname:
                continue

            parent_path = self._path_by_cid(client, str(ev.get("parent_id") or ""))
            if not parent_path:
                continue
            full = parent_path.rstrip("/") + "/" + fname

            if not any(full == r or full.startswith(r + "/") for r in roots):
                continue

            # 目录事件交给 MP2 自行遍历；文件事件按后缀过滤
            is_dir = str(ev.get("file_category")) == "0"
            if not is_dir:
                ext = Path(fname).suffix.lower()
                if ext not in (getattr(self._plugin, "_media_ext", None) or DEFAULT_EXTS):
                    continue

            logger.info("【网盘整理】命中待整理：%s" % full)
            time.sleep(3)
            self._submit(storage, full)

        self._save_cursor()

    def _loop(self):
        from p115client import P115Client

        client = None
        storage = ""
        while not self._stop.is_set():
            try:
                if not self._enabled():
                    self._stop.wait(self._interval)
                    continue
                if client is None:
                    drive = getattr(self._plugin, "_cloud_drive", None)
                    cookies = getattr(drive, "cookies", "") if drive else ""
                    if not cookies:
                        cookies = str(self._cfg().get("cookies") or "")
                    if not cookies:
                        self._stop.wait(self._interval)
                        continue
                    client = P115Client(cookies)
                    storage = str(
                        self._cfg().get("pan_transfer_storage")
                        or "clouddrive2"
                    )
                    self._load_cursor()
                    logger.info("【网盘整理】客户端就绪")
                self._tick(client, storage)
            except Exception as e:
                logger.warning("【网盘整理】循环异常：%s" % e)
                client = None
            self._stop.wait(self._interval)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="CloudSubscribePanTransfer"
        )
        self._thread.start()
        logger.info("【网盘整理】已启动（间隔 %s 秒）" % self._interval)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        logger.info("【网盘整理】已停止")
