# 巷味旅行 P0 Solver

AI 行程规划求解模块。规则版本：`policyVersion=8`，对应 v23 规格。

求解器已挂回原 Flask 网站：原站页面、旧行程功能和 solver 共用同一个 Flask app 与运行目录。5051 仅保留为无旧站依赖的独立开发入口。当前未 commit、未 push。

## 在原站中启动

按原项目方式启动 `app.py`（本地常用 5050），然后访问：

```text
http://127.0.0.1:5050/solver/
```

短链 `/planner` 会跳转到 `/solver/`；原 `templates/travel.html` 顶部导航和旧规划表单提示中也有入口。

原站挂载前缀为 `/solver`，因此接口为 `/solver/plan`、`/solver/plan/<id>` 等。

## 独立开发入口（5051）

```bash
cd /Users/xiang/dev/food_web
.venv/bin/python plan_app.py
# http://127.0.0.1:5051/
```

健康检查：

```bash
curl http://127.0.0.1:5051/health
# 原站挂载时为 http://127.0.0.1:5050/solver/health
```

如端口被旧进程占用，可只重启 5051：

```bash
lsof -ti tcp:5051 | xargs kill -9 2>/dev/null || true
nohup .venv/bin/python plan_app.py >/tmp/xwy_plan5051.log 2>&1 &
echo $! >/tmp/xwy_plan5051.pid
```

## 测试

```bash
cd /Users/xiang/dev/food_web
.venv/bin/python -m unittest discover -s tests_solver
```

测试全部使用合成坐标、fake 矩阵客户端或录制结构，不请求真实高德接口。

## 环境变量

从项目根目录 `.env` 读取：

- `AMAP_WEB_KEY`：高德 Web 服务 key。未配置时距离矩阵返回失败状态，不影响页面和离线测试。

## 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 5051 单页 |
| GET | `/health` | 健康检查 |
| GET | `/geocode?address=&city=` | 高德地理编码代理 |
| GET | `/place?keyword=&city=` | 高德 POI 搜索代理 |
| POST | `/plan` | 创建异步方案；同步容量/参数错误不生成 planId |
| GET | `/plan/<id>/progress` | 排队、矩阵、枚举进度 |
| GET | `/plan/<id>` | 获取结果 |
| GET | `/plan/<id>?replay=<snapshotId>` | 快照回放 |
| POST | `/plan/<id>/revise` | 合并 patch、必去点确认缩短、失败路段强刷 |
| POST | `/plan/<id>/cancel` | 取消；未开始日期不生成空 DayPlan |

除创建外，`/plan/<id>` 接口需要请求头：

```text
X-Plan-Owner: <创建时返回的 ownerToken>
```

token 明文只在创建响应和浏览器 localStorage 中保存；服务端只存 SHA-256 hash。

## 当前求解口径

- 1–3 天，每天 09:00 从同一设定起点出发，20:00 为离开时刻上限，`leaveAt == 20:00:00` 算通过。
- 未指定日期的 POI 使用统一 first-fit；容量估算使用直线距离和乐观速度下界。
- 交通仅步行、可选打车；3000m 是提示/升级阈值，不是安全判断。
- 营业时间只有在来源可信、星期覆盖可判定或用户针对目标日期补充后，才产生确定违规。
- 低可信、跨午夜、星期覆盖不完整、缺少营业时间均进入 unknown/U，不伪装成确定闭馆或超时。
- `infeasible` 只表示当前 P0 的贪心营业段选择、排列枚举和缩短策略未找到安排；`provenHardImpossibility=false`。
- 矩阵 N×N 是查询候选；只有最终选中排列的相邻有向段进入时间递推。

## 已实现的调整动作

- 单点缩短、多点逆序累试缩短、必去点第二轮确认。
- 步行改打车、删除 POI、失败/旧缓存路段强制重查。
- 完整周覆盖下的用户确认当日开放。
- 针对当前 plan、当前日期补充同日营业时间；重复提交保留 `supplyHistory`。
- 多营业段选择 patch。
- 多轮 revise 的 leg/stay override 按标识替换，removed POI 累积，单值营业 override 按最新值替换。

## 数据与运行目录

```text
runtime/plan/<planId>/state.json
runtime/plan/<planId>/request.json
runtime/plan/<planId>/result.json
runtime/plan/<planId>/snapshots/<snapshotId>.json
runtime/matrix_cache/
```

`PlanStore` 使用单 plan flock 串行化状态读改写。当前锁适用于单机单实例。

## 已知边界

- 取消会在排队等待、日期切换和每次矩阵请求发起前生效；正在进行的单次外部 HTTP 不能被强杀，仍依赖 25s HTTP timeout、重试上限和每日预算收尾。
- 高德 POI 文本搜索的 `biz_ext.open_time` 简单时段会作为“待确认参考”返回并可填入表单；周计划、跨午夜、多时段或缺失数据不越级判定，仍需用户确认/补充或后续 POI 详情接口。
- 自动分天容量诊断是直线乐观估算；跨城且 adcode 可判定时会在创建时返回 `POI_OUT_OF_CITY`。
- 多天、跨城、酒店/每日起点切换尚未进入 P0。
- 未开始日期在取消结果中直接省略，不生成空天。
