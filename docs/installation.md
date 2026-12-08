# 发布和安装

## 提交到 GitHub

在 GitHub 仓库的 main 分支提交源码包解压后的文件和文件夹。上传时保留目录层级，两个 __init__.py 应分别出现在 plugins.v2/domesticsubscribe/ 和 plugins.v3/domesticsubscribe/ 内。仓库根目录要能看到 package.v2.json、package.v3.json 和两个 plugins 目录。保留隐藏的 .github/ 文件夹可启用发布工作流。

## 创建 Release

在 GitHub **Actions → 插件检查与发布 → Run workflow** 中选 v2 或 v3。测试通过后，工作流在当前提交上创建相应 Release。每代版本号独立更新。

| 版本 | Tag | 上传到 Release 的附件 |
| --- | --- | --- |
| V2 | DomesticSubscribe_v2.0.1 | domesticsubscribe_v2.0.1.zip |
| V3 | DomesticSubscribe_v3.0.1 | domesticsubscribe_v3.0.1.zip |

也可以按表格手工新建 Release，并上传对应的插件 ZIP。完整源码包用于提交到仓库，单代 ZIP 用作 Release 附件。

## 安装和更新

1. 在 MP 插件市场设置添加 GitHub 仓库首页地址，保存后刷新市场。
2. 搜索「国产影视自动订阅」并安装。已经安装过同 ID 的旧版本时，使用插件市场更新。
3. 保存配置后先运行一次预览，结果在插件详情页。启用定时订阅并关闭预览后，MoviePilot 才会实际添加订阅。

## 排查

- 查不到插件时，先打开仓库 main 分支上的相应索引，核对版本范围和仓库是否公开。V2 最低为 2.12.0，V3 最低为 3.3.1。插件要求 MoviePilot 一级认证。
- 查得到但安装失败时，核对两个代际目录、Release 标签和附件名称。MP 服务端需要能连接 GitHub。
- 插件安装后显示来源错误时，打开插件详情和 MP 日志。确认 MP 服务端能访问对应片库，并配置了媒体识别、资源站点和媒体库。
- 从旧 V3 版升级时保持插件 ID DomesticSubscribe，现有配置、订阅去重记录和可用的轮询进度继续使用。

## 本地验证

    python -m pip install pytest
    python -m pytest tests/v2 -q
    python -m pytest tests/v3 -q
    python scripts/pack_release.py --generation v2
    python scripts/pack_release.py --generation v3

测试以本地宿主模拟核对接口调用、地区与年份筛选、预览写入和定时行为。
