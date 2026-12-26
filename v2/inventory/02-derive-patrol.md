# 02 派生·巡查·审查 — 功能盘点（抽象层）

口径：先归纳「功能本身」，再把代码映射上去。代码基线：`~/workspace/pings-edit`（main detached HEAD，只读盘点）。
范围：derive.py、boardactivity.py、poolqueue.py、stuckloop.py、patrol.py、teamgraph.py、render.py、mergegate.py、rules/。
本部分代码总量：**12,707 行**（含 mergegate 668、rules/ 4006；另相关测试约 11,123 行，不计入）。

---

## ① 抽象功能清单

这部分全部代码只做 **7 个功能**。每个功能一句话：它在回答什么问题。

### F1 谁欠什么（义务派生）
- **回答的问题**：此刻全队每个人（和池）各欠哪些活？
- **输入**：板面全部行、全部 open PR/issue 的事实（状态、verdict、头 sha、作者/推头者）、工单合同（needs/close_when/decide 谓词）、成员心跳。
- **输出**：义务清单——每条含 kind（review/re-review/rework/conflict/work/decide/close/unblock/degraded/stale-lease）、目标、责任人或池、排除名单、证据一句话、建议动作；再按责任人分收件箱、按池汇总。
- 这是本部分的心脏：其余功能要么给它喂判据（F2/F3），要么消费它的结果（F5/F6/F7）。

### F2 一件事算不算过（审查链裁决）
- **回答的问题**：这个 PR 现在能不能合？还缺哪一环？
- **输入**：PR 的 verdict 评论流（绑当前头的 approve/changes、署名人）、作者/推头者、改动面（是否大件）、合入者身份、历史 merge 痕迹。
- **输出**：链是否齐（ok/缺环清单）、适格 approver 名单、大件与否、豁免是否成立；合入时写一条可机械复核的 merge-trace。
- 规则本体只有四条：①verdict 只认绑当前头且在最后一次 changes 之后的；②作者/推头者自审不算；③大件（规范/钱/数据）须两名不同人，一般件一名；④合入者须是（最后一名）approver 本人。外加两条例外通道：维护人类 PR 路由、自合/豁免合入（须留痕）。

### F3 状态与期望对表（卡住检出）
- **回答的问题**：哪些东西的状态和它应有的状态对不上、卡住了？
- **输入**：板面行（状态、更新时刻、blocked_by、租约、meta）、GitHub 侧状态（issue 已关/PR 已合）、成员戳（额度、活动时刻）、上一轮的 finding 集（冷却/消解判定）。
- **输出**：finding 清单——每条含类别、对象、卡了多久、证据；外加一份「只计数不出行」的 disclosures（unknown 数等）。
- 现行类别（全部是同一种对表的不同期望式）：行久未更新（stale_unblocked）、实体久未动（stale_entity）、阻塞者闲置（blocker_idle）、ready 无人认领（ready_unclaimed）、进度停滞（progress_stalled/dispatch_stale）、租约过期（lease_expired）、单已关行还开着（closed_issue_open_rows）、行已终结单还开着（held_only）、板面与 GitHub 打架（board_gh_conflict）、成员静默/降级（owner_silent/degraded）。

### F4 池还接得住吗（容量与可认领判读）
- **回答的问题**：池里有多少真能被认领的活、还剩多少能干活的人、队列是不是已经积压到要聚合呈现？
- **输入**：池 ready 行集、成员戳（新鲜度/额度/负载）、各行的能力门标记与排除名单、个人名下 ready 行（名下优先门）。
- **输出**：可认领计数与分列（真可认领／能力门挂起／归因存量）、可派人数、额度耗尽人数、最老排队年龄、是否产能受限；以及逐行判读「某人能不能认领这一行」。

### F5 把结论落成行（巡查落行与防循环）
- **回答的问题**：检出的问题怎么变成板上恰好一行、不重复、不刷屏、办完能自己消？
- **输入**：F3 的 finding 清单、现行板面、历史行（同签名计数）。
- **输出**：新建/更新/关闭的巡查行与归因行；防打架的三个闸：同签名反复出现判循环（loop）、行数上限、逃逸口（escape：waive/decide/close 三式，须第二人确认）。
- 注意：这是唯一**写**板面的功能，其余全是读+算。

### F6 依赖图（谁在等谁）
- **回答的问题**：整张板的阻塞关系长什么样——谁卡着谁、链有多深、环在哪？
- **输入**：板面行的 blocked_by 边、合同 needs 谓词的未满足项。
- **输出**：依赖图（边、深度、环、未满足计数）；给 F1 的 unblock 聚合义务和 F7 的 chain 查询供数。

### F7 呈现（把算出来的东西给人看）
- **回答的问题**：把义务、finding、容量、单行详情排成一页能读的简报。
- **输入**：F1–F6 的全部输出 + 快照新鲜度。
- **输出**：唤醒简报（≤40 行：本人续航包、池可认领、卡点）、find/show/chain/load/stuck/ready 六个只读查询的格式化结果、转交包（handoff pack）。

---

## ② 合并分析：哪些是同一个功能的重复实现

### 合并 1：F3 的十几个检出类别 = 一个「期望式对表」引擎（最大的一笔）
stale 类检出在现行代码里至少有 **四套平行实现**：
- teamgraph.py 的 `board_findings`/`stuck_findings`（约 620 行）；
- boardactivity.py 的活动基线/静默段计算（`stale_baseline`、`stale_segments`、`substantive_activity_at`、`activity_finding`、`progress_stall` 等，约 350 行）；
- derive.py 内部的租约/覆盖/抑制判读（散布在 `_candidates` 板行段）；
- patrol.py 的落行规格表（`_finding_row_specs`，把类别再翻译一遍成行标题/类别）。

每套都要单独回答同一批子问题：什么算「活动」、被 blocked 的时间算不算静默、哪些行是机制行要排除、上一轮报过没有。历史上每修一个误报，就在其中一套里加一个抑制条件，于是四套口径缓慢漂移，又需要第五种机制（归因行，见合并 3）去解释漂移。
**合并后长什么样**：一个对表引擎——输入是统一的「对象×期望式」表（每类一行：对象选择器、期望谓词、静默基线取法、抑制条件），输出统一 finding 结构；类别只是表里的一行数据，不是一段代码。预计 F3 从约 2,600 行降到 600 行以内。

### 合并 2：F2 的审查判读有三个副本
同一条「verdict 绑头链」规则被写了三遍：derive.py 的 `verdict_chain`（派生面）、mergegate.py 的 `board_gate`/`self_merge_check`（合入门面）、rules/close.py 与 rules/mergeboard.py 的关单/路由面。再加上 merge-trace 的生成与解析（derive 生成、文员对账解析）、豁免判读、自合判读各一份。每次规则微调要同步改多处，改漏一处就是「派生说能合、正门说不能合」类事故（历史上反复出现）。
**合并后长什么样**：一个纯函数 `chain_state(pr_facts) -> {stage, approvers, missing[]}`，派生、合入门、关单、对账全部只调它；merge-trace 降为该函数输出的一行序列化，不再有独立的解析/对账逻辑。

### 合并 3：归因行体系 + gap_category = 给 F3 误报打的补丁，应整类删除
归因行（stuckloop.py 后半约 330 行 + patrol.py 落行段 + boardactivity 的 `fix_inflight_suppression` + poolqueue 的归因存量分列与 `carried_stock_carrier` 一族约 120 行，合计约 700–800 行）回答的问题是：「这个 finding 为什么会出现？是工具缺口还是真卡住？」——它存在的唯一原因是 F3 会误报、且误报需要一条板行去承接解释，再配 gap_category 机读分类（missing_state/transition/derivation/exit/dependency/reminder、external_blocked）登记缺口类别、再配「归因行不许自触发」「归因行抑制原 finding」「归因存量在容量里单列」等二阶规则。**这是补丁的补丁**：finding 本来就该自带「为什么报」的证据字段；分类统计是报表需求，不该占用板面行和认领机制。
**合并后长什么样**：不存在。finding 自带 evidence 与抑制原因；缺口分类降为 finding 上的一个枚举字段，供周报聚合，不落行、不进池、不参与容量计算。

### 合并 4：capability 两套判读（机读标记 vs 标题猜词）= 一个功能写了两遍，删猜词
「这一行需要谁才能干」本应只有一个数据源：行 meta 里的机读 capability slug（boardactivity 的 slug 解析/持有者判读，约 150 行，是正本）。但存量行没标记，于是又长出标题猜词：poolqueue 的 `CAPABILITY_SUSPECTED_WORDS` 词表扫标题猜能力（约 40 行判读 + 分列呈现约 100 行）、boardactivity 的标题正则门（`capability_title_gate_errors`）、以及每次补词都要动的四处登记（词表、版本号沿革、registry、测试）。猜词永远补不全，是本仓补丁密度最高的区域之一。
**合并后长什么样**：只剩机读标记一条路；存量行一次性批量补登 meta 后，猜词路径（suspected 分列、标题门、补词流程）整类删除，约省 250 行及全部补词型 PR。

### 合并 5：预期等待（hold）残留 = 已删除功能的化石，应整类删除
「预期等待」功能本体早已删除（版本号 43 号条目就是删它），但残留散布各处：derive 的 hold 暂停集与「等待者均在预期等待」抑制、boardactivity 的 `gate_waiting`/`gate_resume_at` 一族、teamgraph 与 patrol 里对 hold 的兼容判读、render 的等待呈现。现行唯一合法的等待表达是 blocked_by 指向具体承接行。
**合并后长什么样**：不存在。所有「等」只认 blocked_by 边，F6 依赖图原生表达；hold 相关判读约 200 行整类删除。

### 合并 6：F1 里的呈现编排（定向/扩呈现/确认复核）大半是防抖与防误认领的补丁
derive.py 2236 行中约三分之一不在「算谁欠什么」，而在编排呈现：义务出现防抖（streak≥2 或 ≥5 分钟才呈现）、消解防抖（消失多留一轮标 dissolving）、审查义务的定向呈现→30 分钟无人认领扩呈现、确认复核者定向、误认领留池、已认领撤池……这些解决的是「义务每轮重算会闪烁/会被抢/会重复打扰」——全是**因为义务被当成有状态的实体在管理**才需要。
**合并后长什么样**：义务是每轮全新算出的视图，闪烁由呈现层按 id 做集合差分即可（见下节）；定向/扩呈现只保留一条规则——审查义务先定向适格者、超时进池，两段式，不再有确认复核者这类三阶概念。预计省 500 行以上。

### 合并 7：F7 的六个查询各写一套判读
render.py 的 find/show/chain/load/stuck/ready 六个查询各自重算一遍「这个行卡没卡、这条链通不通、这个 PR 能不能合」，与 F1/F3/F6 口径靠人工保持一致（ready 判读就是 F2 的第四个副本）。
**合并后长什么样**：查询层零判读，只格式化 F1–F6 的统一输出；render 从 990 行降到约 300 行纯排版。

---

## ②′ 特别问题：义务改为每轮无状态全新派生后，哪些机制整类不存在？

结论：**可以整类删除的约 3,500–4,500 行**（占本部分约三分之一），逐类如下。

| 整类删除 | 现行规模（约） | 为什么无状态后不需要 |
|---|---|---|
| 出现/消解防抖（APPEAR_STREAK、dissolving、prev state 回传） | derive 约 120 行 | 义务不再是实体，没有「上轮有这轮没」的身份问题；呈现层对两轮结果做集合差分即可，差分逻辑一处通用 |
| 归因行体系 + gap_category（含落行、抑制、自触发防护、容量单列） | 约 750 行 | finding 是当轮计算结果，自带证据；没有「一条 finding 在板上活了很久需要解释」的存量物 |
| capability 标题猜词（suspected 词表/分列/标题门） | 约 250 行 | 与无状态无关，但同批处理：数据源只剩机读 meta |
| 预期等待 hold 残留判读 | 约 200 行 | 等待只剩 blocked_by 一种表达 |
| merge-trace 对账与回溯审计（MACHINE_LINE_AUDIT_EPOCH 等时点门、存量回溯落行） | derive 约 200 行 + mergegate 对账段 | 无状态派生只判当前 PR 的当前链；历史合入是否合规是离线审计报表，不进实时派生 |
| 派生认领行回收/存量行出口（done_obligation_row 匹配、resolved_stock_closeable、carried_stock_carrier 一族、merged_review_escape） | 约 400 行 | 义务不落行就没有「派生行办完要回收、存量行要找出口」的问题；板上只剩人手落的行 |
| patrol 落行的幂等/防循环大半（同签名计数、LOOP 检测、CHECK/OWNER 上限、zombie 行清理） | patrol+stuckloop 约 500 行 | 若 F5 只落「检出汇总」一类行或干脆不落行（finding 只进简报与收件箱），防循环对象不存在；保留极小的同轮去重即可 |
| suspended（挂起）作为义务属性的全套编排（hold 集、blocked 挂起、冲突挂起、suspend_reason 文案分支） | derive 约 150 行 | 挂起 ＝ 该义务的期望式里带前置条件，对表引擎里就是一条不触发的期望式，不需要独立状态位 |
| verdict 身份未知/机读行缺失的 degraded 出声通道 | 约 100 行 | 降为 F2 输出 missing[] 里的一项，呈现层一行带过，不再是独立义务类别 |

保留且仍必需的：F1 的义务类别本体（review/rework/conflict/work/decide/close/unblock/degraded-成员静默/stale-lease——这些是对真实世界状态的回答，不是补丁）、F2 四条审查规则、F3 期望式表、F4 容量判读、F6 依赖图。其中 degraded（成员心跳过期）保留：它回答的是「人不见了」，与状态管理方式无关。

---

## ③ 每个抽象功能对应的现有代码总量

按文件主归属映射（一个文件主要服务一个功能；跨功能的以主要消费者计，数字为约数）：

| 功能 | 主要代码 | 行数 |
|---|---|---|
| F1 谁欠什么（义务派生） | derive.py 2236（其中约 800 为 F2/F3 的内嵌判读与呈现编排，合并后归位） | 2,236 |
| F2 审查链裁决 | mergegate.py 668 + rules/mergeboard.py 449 + rules/reviewhold.py 65 + rules/checksready.py 81 | 1,263 |
| F3 状态与期望对表 | teamgraph.py 999 + boardactivity.py 998 + rules/scans.py 556 | 2,553 |
| F4 池容量/可认领 | poolqueue.py 811 + rules/quota.py 55 | 866 |
| F5 巡查落行与防循环 | patrol.py 999 + stuckloop.py 1,000 | 1,999 |
| F6 依赖图 | derive.py 内 `_dependency_graph` 约 90（已计入 F1 行） + teamgraph 索引/链度量约 200（已计入 F3 行） | （含上） |
| F7 呈现 | render.py 990 | 990 |
| 判据登记与谓词库（F1–F3 共用） | rules/registry.py 193 + rules/predicates.py 706 + rules/close.py 995（关单判据，F1/F2 共用） + rules/command.py 572、harddep.py 64、lease.py 174、policy.py 88（命令/租约面，非本部分核心，单列） | 2,792 |
| **合计** | | **12,707**（+mergegate 已计入 F2；总计与上文 13,375 的差为 mergegate 之外的 rules/command 等周边，口径见注） |

注：文件级原始行数——derive 2236、boardactivity 998、poolqueue 811、stuckloop 1000、patrol 999、teamgraph 999、render 990、mergegate 668、rules/ 合计 4006，**总计 12,707 行**（正文首行口径以此为准）。

### 重写后的规模预估（同一功能集）
- F1 义务派生（无状态、期望式驱动）：约 700 行
- F2 审查链（单点纯函数 + 合入门薄封装）：约 350 行
- F3 对表引擎 + 期望式表：约 600 行
- F4 容量判读：约 250 行
- F5 落行（或不落行，只出简报）：约 150 行
- F6 依赖图：约 200 行
- F7 呈现（纯排版）：约 300 行
- **合计约 2,550 行**，为现行 12,707 的约 **20%**。差额主要来自：重复判读合并（F2 三副本、F3 四套）、补丁疤痕整类删除（归因行、猜词、hold 残留、防抖、存量行回收）、登记类镜像（registry 与代码常量的双写）。
