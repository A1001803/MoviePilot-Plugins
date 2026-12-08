# 国产影视自动订阅

适用于 MoviePilot **V2.12.x** 和 **V3.3.1 起的 V3 版本**。插件查询豆瓣、猫眼、优酷、爱奇艺和腾讯视频，核对身份、年份、出品地区和首播时间，通过 MoviePilot 原生订阅添加作品。

默认补库 **2010–2026 年（含首尾）**的国产电影和电视剧。电视剧从 2027 年起继续追更，电影默认补到 2026 年。新剧每轮优先检查，历史片库按年份和页码轮询。

## 在 MoviePilot 安装

在 MoviePilot 的 **插件 → 插件市场设置 → 插件仓库地址** 添加此 GitHub 仓库首页地址。刷新市场，搜索 **国产影视自动订阅**。后端版本会选择相应的插件索引。

| 后端 | 市场索引 | 插件版本 | 使用说明 |
| --- | --- | --- | --- |
| V2.12.x | package.v2.json | 2.0.1 | [V2 设置说明](plugins.v2/domesticsubscribe/README.md) |
| V3.3.1 起的 V3 | package.v3.json | 3.0.1 | [V3 设置说明](plugins.v3/domesticsubscribe/README.md) |

首次保存时保留「预览模式」，勾选「保存后立即执行一次」。在详情页查看来源状态和候选。确认后关闭预览并开启「启用定时订阅」。详情页保留最近新增的订阅记录。

## 仓库结构

    .
    ├── .github/workflows/release.yml
    ├── docs/installation.md
    ├── icons/domesticsubscribe.png
    ├── package.json
    ├── package.v2.json
    ├── package.v3.json
    ├── plugins.v2/domesticsubscribe/
    ├── plugins.v3/domesticsubscribe/
    ├── scripts/pack_release.py
    └── tests/

每代插件目录都包含入口、宿主适配、片库、识别与订阅、轮询、表单和文档。两个版本各自独立安装。发布脚本会校验市场索引和入口元数据，并检查两个版本共用的逻辑文件是否一致。

[发布、更新和故障排查](docs/installation.md)

## 参考与许可证

- [官方豆瓣榜单订阅](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/doubanrank)
- [官方猫眼榜单订阅](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/maoyanrank)
- [MoviePilot 代际索引和发布指南](https://github.com/jxxghp/MoviePilot-Plugins/blob/main/docs/Repository_Guide.md)
- [腾讯视频探索](https://github.com/DDSRem-Dev/MoviePilot-Plugins/tree/main/plugins.v3/tencentvideodiscover)
- [爱奇艺探索](https://github.com/qsxazcv/MoviePilot-Plugins/tree/main/plugins.v3/iqiyidiscover)

GNU GPL v3.0。详情见 LICENSE。
