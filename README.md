# lc-source

LiveContainer 个人应用更新源。GitHub Actions 每 6 小时拉各 app 最新 release 生成 AltStore 格式 `apps.json`，发布为固定 tag `source` 的 release asset。

## 订阅 URL

```
https://github.com/luoch-creator/lc-source/releases/download/source/apps.json
```

lc「源」页添加上面的 URL；装 LCStrengthen 后可显示更新角标并一键覆盖更新。

## 维护

- 加自动跟踪的 app：编辑 `track.json`（GitHub repo 型 / html-url 型 / upstream-json 型）
- 手动钉直链：编辑 `manual.json`
- 本地验证：`GH_TOKEN=$(gh auth token) python3 generate.py`
