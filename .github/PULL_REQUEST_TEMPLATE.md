## 这个 PR 做了什么

<!-- 一句话说明改了什么、为什么改 -->

## 关联的 Issue

<!-- 例如 Closes #12；没有可留空 -->

## 测试情况

| 项目 | 说明 |
| --- | --- |
| 测试环境 | Windows 版本 / 应用宝版本 / 番茄 App 版本 / 缩放 |
| 验证方式 | 实机操作 / 截图对比 / 日志 |
| `python -m py_compile fanqie_moyu.py` | 通过 / 未跑 |

<!-- 涉及滚动/翻页的改动，请附「下一屏 → 上一屏」来回截图对比数据。 -->

##  checklist

- [ ] 一个 PR 只做一件事
- [ ] 没有提交 `fanqie_moyu.json`、`fanqie_moyu.log`、截图、exe 或个人路径
- [ ] 更新了相关文档（README / CHANGELOG / docs）如有必要
- [ ] 没有在 LL 鼠标钩子里吞掉 `WM_MOUSEMOVE`（会导致光标冻结）
