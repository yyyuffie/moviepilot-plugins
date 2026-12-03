# MoviePilot 第三方插件源（个人维护）

仅包含一个打过补丁的插件，供本人使用。

## 包含插件

| 插件 | 版本 | 说明 |
|---|---|---|
| CloudDriveDisk | 3.0.3 | 原作者 DDSRem，本仓库打了兼容性补丁 |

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
