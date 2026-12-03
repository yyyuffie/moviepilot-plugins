# MoviePilot 第三方插件源（个人维护）

仅包含一个打过补丁的插件，供本人使用。

## 包含插件

| 插件 | 版本 | 说明 |
|---|---|---|
| CloudDriveDisk | 3.0.3 | 原作者 DDSRem，本仓库打了兼容性补丁 |
| CloudSubscribe | 1.7.14.1 | 原作者 odomu，本仓库打了 STRM 联动补丁 |

## CloudDriveDisk 补丁说明

**问题**：MoviePilot v3.3.0 引入「多实例存储」后，存储实例身份快照校验使用

```python
_INSTANCE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}\Z")
```

只接受 ASCII。原版插件把 `_disk_name` 写成中文 `"CloudDrive储存"`，导致：

- 整理报 `不支持的存储类型：CloudDrive储存`
- 报 `整理存储身份快照的首项或提供方关系无效`
- `storage.list` 返回 403 `Agent 只能浏览已验证的存储目录`

**改法**：`plugins.v3/clouddrivedisk/__init__.py` 第 57 行

```python
_disk_name = "clouddrive2"   # 原为 "CloudDrive储存"
```

**升级注意**：从本仓库安装后，`Storages` 里旧的 `CloudDrive储存` 实例需要删掉重建
（MoviePilot 不允许原地修改存储 type），`Directories` 的 `storage` / `library_storage`
要改成 `clouddrive2`。

**要求**：MoviePilot >= 3.3.0。低于此版本不需要本补丁。

## 添加到 MoviePilot

插件市场 → 添加插件源：

```
https://github.com/yyyuffie/moviepilot-plugins
```

## 版权

插件原作者 [DDSRem](https://github.com/DDSRem-Dev)，遵循其原始许可。
本仓库仅包含为适配 MoviePilot v3.3.0 所做的必要修改。

## CloudSubscribe 补丁说明

**问题**：插件转存资源到 `/115未整理` 后，MoviePilot 的远程目录监控依赖「增量快照」，而快照逻辑要求子目录的 `modify_time` 晚于游标才会下钻。

通过 CloudDrive2 移动目录时，**115 只刷新父目录的 mtime，子目录 mtime 保持原值**（可能是几个月前）。结果整棵旧目录在快照第 2 层就被跳过，日志一直显示「发现 0 个文件」，不会触发整理，CMS 也就收不到 `move_file` 事件、不生成 STRM。

**改法**：`handlers/sync/service.py` 新增 `_trigger_mp_transfer()`，在转存成功后直接调用 MoviePilot 整理链：

```python
from app.chain.transfer import TransferChain
TransferChain().do_transfer(
    fileitem=fileitem,
    background=False,
    mediainfo=mediainfo,        # 透传插件已识别好的媒体信息，避免文件名识别失败
    media_source="themoviedb",
    media_id=tmdb_id,
)
```

`handlers/sync/movie.py` 在转存成功后调用它（仅 `organize_after_transfer=False` 时）。

**效果**：绕过目录监控轮询与快照，文件立即被整理进库，115 侧产生 `move_file` 事件，CMS 据此生成 STRM。

**注意**：`organize_after_transfer=True`（插件自带整理）时不触发，避免与插件自身逻辑冲突。
