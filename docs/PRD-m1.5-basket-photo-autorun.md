# M1.5 清单缩略图与一键求解方案（最终稿 v1.0）

更新时间：2026-12-15

> 评审结论：DeepSeek 第二轮与 ChatGPT 最终轮均认为无 P0、几乎没问题，可交给 Codex 分模块开发；千问第一轮提出的 3 个 P0 已在 v0.2–v1.0 闭合。千问第二轮因网页会话未返回有效结论，不计为通过。
>
> v1.0 吸收 ChatGPT 最终 P1：pending 超时只转为“状态陈旧”而不解除保护；`?plan=` 不清理无法关联的未知 pending；POST 成功后的轮询失败保留 planId 并提供“继续查询”，不等同于重新提交；nonce 明确为 best-effort 防重放，localStorage 写入失败时阻止自动提交。
>
> 产品目的：让用户从图一的清单体验尽量直接到达图二的路线结果；技术防重和存储保护只是底线，不能替代体验判断。当前 `DraftStore.begin()` 总是创建新 `draftId`，但 nonce 仍用于复制链接、刷新和跨标签页顺序重放防护。

## 1. 用户诉求

1. 「本次路线清单」右侧抽屉中的每个地点显示图片，和发现页卡片形成一致识别。
2. 点击底部主按钮后不再到 solver 页手动点第二次「生成路线」；自动进入求解进度并展示时间轴/冲突结果。

参考截图：

- 清单抽屉：<https://aka.doubaocdn.com/s/TORCMDTWTr>
- solver 结果：<https://aka.doubaocdn.com/s/0ca33CpgKz>

## 1.1 产品目的与方案判断

用户要的不是“多一个确认页”，也不是理解 nonce/pending，而是：

1. 在右侧清单里通过图片确认自己选了哪些地点；
2. 不再经历“去确认路线 → solver 表单 → 再点生成路线”的停顿；
3. 一次主操作后直接看到类似图二的求解进度、时间轴、步行/停留和距离信息。

因此，v0.3 的主路径必须是**结果优先**，而不是自动填完表单后仍把完整参数面板摆在移动端首屏。

推荐的最小实现不是把整套 solver 复制进发现页抽屉，而是复用现有 `/solver` 页面并增加 `autorun` 结果聚焦状态：

- 跳转后自动导入、自动提交；
- 请求成功进入轮询或最终结果时，桌面端让结果列成为视觉主区域，移动端折叠/隐藏左侧长表单，自动滚动到进度或结果；
- 求解失败、容量不足、营业时间无效或用户主动选择“调整参数”时，再展开表单和返回清单入口；
- 冲突补充、距离矩阵、revise 等复杂交互继续使用已经实现的 solver 结果区，避免在窄抽屉里重写一套。

需要外部 AI 重点判断：这个“同页结果聚焦”是否足以匹配“直接生成图二”，还是用户预期必须在发现页抽屉内原地出结果。若判断必须原地出结果，应明确列出需要移植的最小结果组件和工作量，而不是含糊地说“体验更好”。

## 2. 当前代码事实

- 搜索 POI DTO 已有 `photoUrl`，发现页 `poiCard()` 已渲染图片和 `onerror` 首字兜底。
- `identityFromPoi()`、`makeFavorite()`、`makeBasketItem()` 未持久化图片；收藏加入清单、刷新后会丢图。
- 收藏抽屉 `renderFavorites()` 也只有文字结构。
- 清单行 `basketItemNode()` 无缩略图。
- 发现页 `#generateDraftBtn` 完成本地校验后调用 `drafts.begin()`，跳转 `/solver/?draft=<draftId>`；按钮文案为「去确认路线 →」。
- 当前 `createDraft(params)` 在 `begin()` 路径总是生成新的 `draftId`，不会复用旧草稿；`update()` 才会合并未过期 existing。
- `bridge.js` 已负责草稿导入、表单映射、过期/空清单 banner、容量 422 回填和「返回清单修改」链接；导入结束不会自动提交。
- `plan_page.html` 的 `#submit.onclick` 负责 `collectRequest()`、POST `/plan`、保存 owner token、轮询和渲染；422/429/其他错误有页面内错误区。
- `LocalCollection.writeJson()` 与 `DraftStore.save()` 目前没有配额异常降级。

## 3. 产品范围

### 3.1 本期做

- 收藏、清单记录持久化安全图片 URL。
- 清单行和收藏抽屉展示缩略图，无图/坏图显示首字兜底。
- 发现页主按钮改为「生成路线（N 个点）」，一次点击完成草稿创建、跳转、导入和自动求解。
- 自动求解的防重放、提交中断提示、失败后返回清单/手动重试路径。
- 保持 solver 现有时间轴、距离矩阵、冲突修正、容量诊断、排队提示和 revise 能力。

### 3.2 本期不做

- 不把完整 solver 时间轴、矩阵和冲突表单重写进发现页抽屉；本期通过 solver 结果聚焦减少跳转感。
- 不做图片上传、图片二进制本地化、相册选择或版权信息后台。
- 不做后端幂等键、账号云同步或方案历史列表。
- 不删除 solver 参数表单；自动求解成功时可折叠，失败或用户主动调整时必须能重新展开。

## 4. 数据与图片方案

### 4.1 字段

在 `Favorite` 和 basket item 顶层增加：

```json
{
  "photoUrl": "https://...",
  "photoSource": "amap"
}
```

约束：

- 仅用于展示，不参与 `dedupeKey`、`solverPoiId`、指纹、去重、容量诊断、草稿 ID 或 solver 请求。
- `buildPlanRequest()` 继续显式挑选 solver 字段；测试断言请求体不含 `photoUrl`、`photoSource`。
- `photoSource` 本期只允许 `"amap"` 或 `null`；`manual`/`user_upload` 仅预留枚举，不实现上传。
- 从收藏加入清单时，`makeBasketItem(favorite)` 必须复制这两个字段。

不改成 `media` 对象：当前只有一个展示 URL，顶层字段迁移成本最低；未来需要版权、尺寸、多图或上传时再增加 `media`，旧字段可兼容读取。

### 4.2 URL 归一化

新增纯函数 `isSafePhotoUrl(value, baseUrl?)` / `photoFieldsFromPoi(poi)`：

- 空值、非字符串、`javascript:`、`data:`、`vbscript:` 等返回 `null`。
- 绝对 URL 仅允许 `http:` / `https:`。
- 同源相对路径可基于 `location.origin` 解析后允许；协议相对 `//host/...` 按当前协议补全并校验。
- 不允许把未校验字符串直接赋给 `img.src`。
- 读取旧收藏/清单时也在渲染或 Store 归一化入口执行同一校验，避免历史脏数据进入 DOM。

说明：`data:` 图片即使可用也不写入 localStorage，避免少量内联图迅速撑爆配额；无图时使用首字色块。

### 4.3 配额保护

收藏和清单持久化增加统一的 quota fallback：

1. 正常序列化并写入。
2. 若捕获 `QuotaExceededError`，复制内存状态并剥离所有条目的 `photoUrl`、`photoSource` 后重试一次。
3. 剥离图片只影响本地展示缓存，不影响名称、ID、营业时间、备注和 solver 字段。
4. 若剥离后仍写入失败，向上层返回/抛出可识别的存储已满错误，UI 提示“本地存储已满，请删除部分收藏或清单后重试”，不能静默声称保存成功。
5. 不做启动时复杂体积预测；以真实写入异常后的降级重试为准，避免预测阈值与浏览器实际配额不一致。

跨标签页合并时，`photoUrl` 与 `photoSource` 必须作为同一组字段选择，不能 URL 跟随一条记录、source 跟随另一条记录。整组按“非空优先；两者都非空时跟随较新的 `updatedAt`；较新记录无图但旧记录有图时保留旧图组”处理，避免 LWW 把已有图片覆盖为空或造成来源错配。

## 5. UI 方案

### 5.1 清单条目

`.basket-item .item-head` 调整为：

- 左侧 64×64 圆角封面；视口宽度 ≤360px 时为 56×56。
- 中间标题/地址区域 `min-width: 0`，长文本省略。
- 右侧「移除」按钮 `flex-shrink: 0`，不被长标题挤出。
- 图片 `loading="lazy"`、`referrerpolicy="no-referrer"`、`object-fit: cover`、`alt` 使用地点名。
- 无图或加载失败时渲染首字色块；首字使用 `Array.from(name || "·")[0]`，避免 emoji 代理对截断。
- `onerror` 触发后先置空错误处理，再用首字节点整体替换 `<img>`，避免坏兜底图循环触发。

下方停留、必去、用餐、备注、营业时间编辑区保持现有结构。

### 5.2 收藏抽屉

收藏条目复用同一个 `basketThumbNode(item)` / `photoOrInitial()` 视图函数，避免发现页、收藏页、清单页三套兜底逻辑。收藏数据本期已存图，因此同步展示，避免“发现页有图、收藏抽屉无图”的断层。

### 5.3 主按钮与结果优先模式

- 按钮文案：`生成路线（N 个点）`；N 为当前城市清单数量。
- 点击后的校验、toast 和 blocker 行为不变；校验通过后立即禁用按钮并显示“正在生成路线…”，跳转失败或创建草稿异常时恢复按钮。
- 跳转 URL 带 `autorun=<nonce>`；solver 自动导入并提交。
- 自动提交请求已创建、进入轮询后，给 `body` 增加 `xwy-result-focus`：
  - 使用极简结果页头，仅保留“返回清单”“调整参数”等当前任务动作，隐藏无关导航；
  - 移动端将左侧输入卡片折叠为“路线参数（已按清单生成）”可展开条，默认只显示结果；
  - 桌面端维持双栏，但将结果列滚动/聚焦到首屏，弱化左侧表单；
  - 进度卡、时间轴、距离矩阵和冲突卡片仍由现有 solver 渲染。
- **POST 尚未成功创建方案前**，同步校验失败、草稿过期、清单为空、422、429、未知请求错误或用户点击“调整参数”时，退出结果聚焦并展开参数/错误区。
- **POST 已成功并获得 `planId` 后**，轮询超时或结果读取失败不得当作“方案未创建”，也不得自动重新 POST；保留结果聚焦错误卡和 `planId`，提供「继续查询」（重新进入轮询/读取已有方案）与「调整参数」。只有用户明确选择“重新生成”并通过 pending 确认后，才允许发起新提交。
- 用户从结果页返回清单修改时，沿用现有 `/explore/` 入口；容量诊断继续回填本地清单。
- 不复制时间轴和矩阵实现；ChatGPT 最终评审也确认 M1.5 不必把完整 solver 搬进抽屉。若后续验证仍有强烈“不能跳页”诉求，再单独立项把进度、时间轴、步行/停留和距离摘要等结果展示层组件化；冲突修正、营业时间补充和 revise 仍留在 solver。

## 6. 一键求解与防重放

### 6.1 URL 与 nonce

发现页每次点击都生成新的一次性随机 nonce（建议 `crypto.getRandomValues` 或现有 `uid("run")`），跳转：

```text
/solver/?draft=<draftId>&autorun=<nonce>
```

`draftId` 负责导入哪份草稿，`autorun` nonce 负责本次自动运行，职责分离。即使未来草稿改为按 requestHash 复用，也不会吞掉用户的新点击。

### 6.2 自动运行前置条件

`?plan=<planId>` 拥有最高优先级：只要存在该参数，就完全跳过 autorun 分支，不发起新 POST，只恢复已有方案轮询/结果。该分支**不主动清理无法关联的 pending**；只有某个 pending 已确认对应成功创建的 plan（正常 POST 成功时已立即清除）才允许移除。无法证明 `planId` 与 pending 属于同一次提交时保留 pending，避免恢复方案 B 时误清未知提交 A 的保护。

没有 `plan=` 时，bridge 完成草稿导入后，仅在以下条件全部满足时请求提交：

1. URL 有合法 `autorun` nonce。
2. 草稿存在、未过期，且至少匹配到一个清单条目。
3. 当前不存在 pending plan 未知提交标记（含超过 5 分钟的陈旧 pending）。
4. `collectRequest()` 同步校验通过。
5. 当前没有正在进行的提交或轮询。

nonce 不能在导入前消费。必须在草稿导入成功、上述条件 1–5 均通过、真正调用提交前才写入消费记录；`consumeAutorunNonce()` 返回 `{consumed, reason}`，reason 至少区分 `ready`、`already_consumed`、`invalid`、`storage_error`。草稿缺失、过期、条目为空或同步校验失败时不消费 nonce、不发起 POST，并展开表单/显示返回入口。

若浏览器禁止或写入 localStorage 失败（隐私模式、配额、安全策略），不得假装已消费后自动提交；应阻止本次 autorun，展开表单并提示“自动运行状态无法保存，请手动点击生成路线”。用户主动手动提交不受 nonce 写入失败阻断。

### 6.3 nonce 消费

使用 localStorage 键：

```text
xwy_autorun_nonce_<nonce>
```

- bridge 在导入和同步校验成功后、POST 前写入消费记录，避免同一 URL 刷新或同浏览器其他标签页重放；导入/校验失败不消费。
- 消费记录保留时间与草稿 TTL 对齐（24 小时），不使用过短的 60 秒，避免慢加载后刷新仍可重放。
- 已消费链接在新标签页打开时只导入草稿，不自动提交，并提示“该自动生成链接已使用，可手动点击生成路线”。
- 用户从清单再次点击会获得新 nonce，不受旧消费记录影响。

这是浏览器端 best-effort 防重放：可防止顺序刷新、复制链接和常规同浏览器重放，但单次 localStorage 检查/写入不是跨标签页严格原子锁，不能承诺多标签页同一瞬间并发时全局只创建一个 plan。极端并发与跨设备重放需后续后端 `clientRequestId` 幂等键解决，本期不阻塞，但测试和文案不得宣称“严格原子/绝对防重复”。

### 6.4 提交中断 pending 标记

在 `plan_page.html` 的提交函数中：

1. POST `/plan` 前写入 `sessionStorage` 键 `xwy_pending_plan_v1`：

   ```json
   {
     "draftId": "draft_...",
     "startedAt": 1765...
   }
   ```

   M1.5 不实现 requestHash/requestKey：当前没有后端幂等查询，保存不稳定的请求摘要不能帮助确认服务端是否已创建 plan，反而制造半成品契约。pending 只表达“该 draft 在近期有一次结果未知的提交”。

2. 收到确定响应后处理：
   - 成功创建 `planId`：立即清除 pending，进入现有轮询。
   - 仅当错误契约明确表示服务端未创建 plan 时清除 pending，例如 `422 DAY_CAPACITY_EXCEEDED`、`429` 或请求参数校验类 4xx；随后执行现有错误/容量回填。
   - 网络中断、请求超时、5xx、响应无法解析或错误码含义未知：保留 pending，因为无法证明服务端没有创建方案。
3. pending 不设置“超时即失效”。`startedAt` 后 5 分钟只用于把展示状态从“提交中/等待确认”切换为“提交状态仍无法确认（陈旧）”；无论经过多久，都不能自动清除、自动放行或自动重新 POST。
4. 页面初始化时若存在 pending（含陈旧 pending）：
   - 不自动提交。
   - 顶部显示警告：“上一次生成请求可能已创建方案，为避免重复调用，请先确认；如确认没有生成，可手动重试。”陈旧状态补充“等待较久仍无法确认服务端结果”。
   - 提供「返回清单修改」「继续查询已有方案」（若本地有 `planId`）和「我确认未创建，手动重试」三个动作；无 `planId` 时不显示“继续查询”。
5. 用户在 pending 未清除时手动点击“重新生成/再次提交”，需要 `confirm()` 二次确认；已明确未创建 plan 的 4xx 清除标记后不弹此确认。
6. 若 URL 已有 `?plan=<planId>`，跳过 autorun 并恢复该方案；不得据此清除无法关联的 pending。正常 POST 成功路径已在拿到 `planId` 时清除自己的 pending。

已知边界：pending 使用 sessionStorage，只覆盖同一标签页刷新、请求挂起和网络中断；用户关闭标签页、浏览器崩溃或重开浏览器后不保证恢复。本期不实现跨会话 pending 表，也不实现后端 `clientRequestId` 幂等；该场景只能依赖用户不要重复提交，并在后续后端幂等中彻底解决。

不提供“查看最近方案”按钮，因为当前没有方案列表接口；不伪造入口。

### 6.5 失败后的路径

- 草稿过期/清单为空：显示「返回发现页重新生成」。
- 坐标、城市、日期、营业时间等同步校验失败：错误区显示原因；若来自清单草稿，同时显示「返回清单修改」链接。
- 容量 422：沿用 bridge 容量回填和「回清单调整」。
- 429：保留当前页，提示稍后手动重试，不自动循环。
- POST 发出后的未知网络/5xx/超时：保留 pending，按 6.4 处理。
- POST 已成功并进入轮询后的查询超时或结果读取失败：保留 `planId` 与结果聚焦状态，显示「继续查询」；这是查询失败，不是重新生成。用户明确选择重新生成时才按 pending 规则确认并发起新 POST。
- 任何自动失败都不做定时自动重试，避免重复创建和持续消耗地图/求解配额。

## 7. 可测试设计

在 `store.js` 导出纯函数，便于现有 Node contract 测试：

- `isSafePhotoUrl(value, baseUrl?)`
- `photoFieldsFromPoi(poi)`
- `consumeAutorunNonce(storage, nonce, options?)`
- `markPendingPlan(storage, payload)` / `readPendingPlan(storage, now)`（返回 `active` 或 `stale`，不按时间删除）/ `clearPendingPlan(storage)`

`bridge.js` 与 `plan_page.html` 的 DOM 流程通过 Python 静态契约测试约束关键接线，真实浏览器做一次冒烟。

### 7.1 Node 契约用例

1. 搜索 POI 的 `photoUrl` / `photoSource` 被收藏和清单记录保留。
2. 收藏对象加入清单时图片字段被复制。
3. `javascript:`、`data:`、`vbscript:`、非法字符串被归一化为 `null`。
4. 合法 `http/https`、同源相对路径和协议相对 URL 按预期保留/补全。
5. `buildPlanRequest()` 不发送图片字段。
6. 存储首次 quota 错误后剥离图片并重试；第二次仍失败时抛出可识别错误。
7. nonce 仅在导入和请求校验通过后写入消费记录；同一 nonce 第一次返回 `ready`、第二次返回 `already_consumed`，新 nonce 不受影响；storage 写入失败返回 `storage_error` 且不自动提交。
8. pending 在成功或明确未创建 plan 的 4xx 后清除；5 分钟后仅变为 `stale`，仍阻止自动提交且不会被删除；未知 5xx/网络错误保留。
9. 跨标签合并时旧图片 URL 与 `photoSource` 成组保留，不会被无图新记录覆盖或错配。
10. pending 标记只保存 `draftId` 与 `startedAt`；POST 成功后立即清除 pending，`planId`/owner token 由现有页面状态和 token 存储承接。手动重试确认、`?plan=` 不清理无关 pending、轮询失败保留当前 `planId` 查询入口的行为符合预期。

### 7.2 静态/接线测试

- `explore.html` 主按钮包含数量文案挂载点。
- `app.js` 清单和收藏渲染使用统一图片兜底函数。
- 跳转 URL 同时包含 `draft` 与 `autorun` nonce。
- `bridge.js` 在无 `plan=`、草稿有效、nonce 可消费且无 pending 时才调用提交；`plan=` 分支优先、不提交且不清理无关 pending。
- `plan_page.html` 提交前后存在 pending 写入/清除逻辑、陈旧状态文案和手动确认；明确未创建 plan 的 4xx 才清除。
- 自动提交进入轮询后存在 `xwy-result-focus` 状态；POST 前校验/提交失败会展开表单，POST 成功后的轮询超时或读取失败保留结果错误卡与“继续查询”，不自动重新 POST。
- 发现页主按钮点击后存在 loading/禁用反馈，异常时恢复。
- 首字兜底节点包含地点名 `aria-label`。

### 7.3 真实浏览器冒烟

使用普洱市区近点「倒生根公园」「公园道」，补全合法营业时间：

1. 搜索卡片有图，加入清单后抽屉立即显示图；刷新后仍显示。
2. 收藏抽屉也显示图；收藏 → 加入清单后仍有图。
3. 点击一次「生成路线（2 个点）」后自动进入 solver 并得到 feasible 时间轴。
4. Network 中正常路径只出现一次 POST `/api/plan`。
5. 提交请求挂起时刷新：出现 pending 警告，不自动 POST；等待超过 5 分钟后文案变为陈旧状态但仍不自动放行，确认后才可手动重试。
6. 复制已消费的 autorun URL 到新标签页：不自动提交；localStorage 不可写时停在手动提交入口而非假装消费。
7. 构造坏图 URL：降级为首字色块且无循环错误。
8. 320–375px 视口下长名称不挤出移除按钮。
9. POST 成功后模拟轮询失败：页面提供“继续查询”，Network 不出现第二次 `/plan`。

### 7.4 回归命令

```bash
node --check static/explore/app.js
node --check static/explore/store.js
node --check static/explore/bridge.js
.venv/bin/python -m unittest discover -s tests_solver
```

## 8. 验收标准

1. 搜索 → 清单、收藏 → 清单、刷新后清单均能显示安全图片或首字兜底。
2. 坏图、手动 POI、旧数据、非法协议不产生裂图或异常写入。
3. localStorage 配额不足时优先剥离图片并保证核心清单可保存。
4. solver 请求体不含图片字段。
5. 参数完整时只需点击一次发现页主按钮；求解中/成功后首屏聚焦进度或图二式结果，而不是停留在长确认表单。
6. POST 前的草稿过期、校验失败、422、429 和明确未创建方案的错误均不自动重试，并展开必要表单或返回清单入口。
7. 刷新、复制 autorun 链接、返回后再次点击不会无提示重复自动提交；nonce 只承诺 best-effort 顺序防重放。
8. 未知提交中断后有 pending 提示；pending 超时只变陈旧而不失效，手动重试需用户明确确认。
9. `?plan=` 恢复已有方案时不创建新 plan，也不清理无法关联的 pending。
10. POST 成功后的轮询失败可继续查询，不会误触发重新生成。
11. 现有 solver 与 Explore 测试不回归，并新增图片、nonce、pending 契约测试。

## 9. 最终产品判断

DeepSeek 第二轮与 ChatGPT 最终轮均确认：M1.5 不必把完整 solver 搬进发现页右侧抽屉。当前方案通过“清单缩略图 + 一次点击 + 自动导入/提交 + 结果聚焦 + 可展开参数条”消除第二次确认，已经匹配用户“直接生成图二信息”的主要目的。

若后续真实使用后仍强烈要求零跳页，再单独立项把 solver 结果展示层组件化；最小原地版本只包含求解状态、时间轴、步行/停留和距离摘要，冲突修正、营业时间补充、容量回填和 revise 仍进入完整 solver。该增强不阻塞 M1.5 开工。
