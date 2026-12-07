# 国产影视自动订阅

适用于 **MoviePilot V3.3.1 及以上的 V3 版本**。插件定时从五个平台选片，根据 MoviePilot 的影视元数据核验片名、年份、出品地区和类型，再将符合条件且尚未入库或订阅的作品添加到 MoviePilot 的订阅列表。

默认补库 **2010–2026 年**的国产电影和电视剧。2027 年起继续自动订阅新播出的国产剧，后续年份同样适用。新剧按播出信息核验，与存量任务同时轮询。电影截止年份可单独调整。

## 发布与安装

1. 在 GitHub 创建一个公开仓库，将源码包解压后的文件上传到仓库 **main** 分支。仓库首页应直接看见 **package.v3.json**、**plugins.v3/** 和 **icons/**。上传时一并保留隐藏的 **.github/** 目录。
2. 可在 GitHub 的 **Actions → 检查与发布插件 → Run workflow** 勾选发布。检查通过后，工作流建立 **DomesticSubscribe_v1.1.0** Release，并上传 **domesticsubscribe_v1.1.0.zip**。仓库已有此版本时，升级代码和索引版本后再发布。
3. 打开 **MoviePilot → 插件市场 → 市场设置**，添加 GitHub 仓库地址（例如 **https://github.com/你的用户名/你的仓库名**）。刷新市场，搜索 **国产影视自动订阅** 并安装。

MoviePilot 市场也可按索引从 main 分支下载源码。随附的 Release ZIP 可直接作为 GitHub Release 资产，标签、资产名称和顶层插件目录需按上述约定保留。

## 第一次运行

1. 在插件配置中保留 **预览模式**，勾选 **保存后立即执行一次**，保存。可在未开启定时任务时单独运行预览。
2. 打开插件详情查看各来源的状态、候选项及失败信息。保持 **起始年份 2010**、**电影截止年份 2026**、**电视剧截止年份留空** 即可跨年追更。从 v1.0.0 升级时，插件会迁移原先早于 2010 年的年份配置。
3. 关闭预览，再执行一次以写入订阅。确认结果后开启定时任务。默认每六小时轮询，每轮最多核验 20 项、实际新增 5 项。新剧列表每轮刷新，存量片库按年份分批补齐。

默认只纳入中国大陆出品或有中国大陆参与出品的作品。香港、台湾可单独勾选。地区依据出品元数据，字幕、语言和播放平台不作为出品地依据。插件会跳过地区或年份无法确认、同名无法区分，以及识别为动画、纪录片、综艺等的条目。

## 五个平台的覆盖范围

| 来源 | 电影 | 电视剧 |
| --- | --- | --- |
| 豆瓣 | 按年份和地区查询片库 | 按年份和地区查询片库 |
| 猫眼 | 经典 Top100，另用豆瓣历年片名查猫眼 | 以豆瓣历年片名为候选，向猫眼核对片名、年份、地区和类型 |
| 优酷 | 按地区和年代查询分类片库 | 按地区和年代查询分类片库，旧剧在「更早」组 |
| 爱奇艺 | 按年代查询影片，使用地区标签选片 | 按年代和地区查询剧集 |
| 腾讯视频 | 按地区和年代查询分类片库 | 按地区和年代查询分类片库 |

猫眼的剧集覆盖受豆瓣候选范围和猫眼检索结果限制。优酷片库部分条目没有年份，此时须由 MoviePilot 在该年代组内找到唯一匹配。部分来源的年份取自平台上线或重映记录，插件最终以 MoviePilot 核验到的年份为准。当年剧集在首播日期到达或已有播出状态后才会订阅。片库覆盖取决于平台目录、分页和元数据。

插件读取的是公开片库元数据。影视订阅由 MoviePilot 管理，能否找到资源取决于你配置的站点、规则和媒体库。运行环境须可访问五个平台以及 MoviePilot 的媒体元数据来源。插件的公网请求使用系统 TLS 校验和运行环境的标准代理变量，例如 **HTTPS_PROXY**。片库接口出现限流、地区限制或响应结构变化时，插件详情会记录对应来源的报错，其他来源仍可继续。

## 验证

    python -m unittest discover -s tests -v

测试用模拟宿主验证订阅写入、去重、地区和年份过滤，使用基于公开片库结构的样例验证解析。本地还对五个平台的真实公开接口进行了探测。需要在实际 MoviePilot 实例进行安装和预览确认。

## 参考与许可证

- [jxxghp 官方「豆瓣榜单订阅」V3](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/doubanrank)
- [逗猫「猫眼榜单订阅」V3](https://github.com/jxxghp/MoviePilot-Plugins/tree/main/plugins.v3/maoyanrank)
- [DDSRem「腾讯视频探索」V3](https://github.com/DDSRem-Dev/MoviePilot-Plugins/tree/main/plugins.v3/tencentvideodiscover)
- [qsxazcv「爱奇艺探索」V3](https://github.com/qsxazcv/MoviePilot-Plugins/tree/main/plugins.v3/iqiyidiscover)
- [MoviePilot V3 插件开发指南](https://github.com/jxxghp/MoviePilot-Plugins/blob/main/docs/Plugin_Development.md)

本项目按 GNU GPL v3.0 发布，见 LICENSE。
