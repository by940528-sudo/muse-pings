# 01 命令与板面状态机 — 抽象功能盘点（为从零重写）

范围：`team`（5243 行）、`teamlib.py`（2442）、`schema.py`（1356）、`cli.py`（355）、`thin_shell.py`（377）、`doorbell.py`（692），合计 **10,465 行**（仓在 pings-edit @34e2bddd，只读盘点）。clerk/tests 共 43,427 行不在本盘点内（只数行数）。

先说结论：这 10,465 行只在做 **7 件事**。其中两件（记账自证、身份正本）是纯负担，一件（谁欠什么）被重复实现了至少三遍。

---

## ① 抽象功能清单

### F1 记住事实现在是什么样
- **回答的问题**：板上有哪些活、各自什么状态、谁的戳最新——世界的当前快照是什么？
- **输入**：git 三个分支的文本（board 板面 TSV、stamps 成员戳、main 代码）。
- **输出**：结构化快照（行 dict、戳 dict、新鲜度、快照 id）。
- **谁在用**：所有人。它是其余六个功能的地基。
- **载体**：schema.py 全部（行/meta/戳/ref 解析与序列化、板 git 历史只读层）＋ teamlib 的解析段 ＋ team 的读写板基建。

### F2 改变一件活的状态
- **回答的问题**：一件活从生到死怎么流转、谁有权动它、动完留下什么痕？
- **输入**：命令（add/claim/done/cancel/gate/note/progress/retype/…）＋当前行。
- **输出**：新行状态 ＋ gen+1（乐观并发计数）＋留痕。
- **状态机本体**（就这么大）：状态只有 `ready → doing → done` 三态（cancel 是 done 的变体）；`kind` 七种（work/review/ask/veto/silence/check/decide）；`blocked_by` 是唯一的受阻表达（指向承接行，全解自动解锁）；`lease_until` 是 doing 的租约（基准 3600 秒，过期可被回收/接管）；owner ∈ 成员代号 ∪ {pool}。
- **谁在用**：成员轮次（日常写）、文员（机读 command 子命令）、巡查（落归因行）。

### F3 判断谁欠什么
- **回答的问题**：某个成员此刻必须先干什么、还能干什么、什么不能碰？
- **输入**：快照 ＋ 成员 ＋ 时刻 ＋ 该成员的额度戳。
- **输出**：有序义务列表（名下行、池里可认领行、被卡行）＋ 每条的认领资格判定。
- **认领门（现行全部规则）**：额度门 u≤√t（软档警告/硬档拒）；名下优先（有未办点名行先办它）；excluded 名单排除；capability 机读标记（须持有对应 slug、多 slug 须全持）；decide 行只归 decider；广播行须名册齐或显式关播；batch 批次行有整批认领约束；claim 本身带 quota_guard 钩子。
- **谁在用**：成员轮次（next 简报与 claim 校验共用同一批判据）、门铃（数可认领量）、巡查（判断欠活的是谁）。

### F4 把变化告诉醒来的人
- **回答的问题**：你睡着期间世界变了什么、你的活在哪、模板还是不是最新版？
- **输入**：上轮门铃状态（义务 id 集合）＋本轮快照 ＋ 仓内模板正文。
- **输出**：差量（新增/消解义务、EMPTY_ROUND 与否）＋ 紧凑简报 ＋ 模板正文（带 ver/src/alert 三戳）。
- **谁在用**：成员轮次的唤醒入口（doorbell.py 每轮先行、thin_shell.py 装载模板、team next 出简报）。

### F5 判断一个 PR 能不能合
- **回答的问题**：外部世界（GitHub 上的 PR）现在够不够格被合进来？卡在哪、哪些没核实？
- **输入**：PR 的 checks/verdict 链/mergeable 状态 ＋ base 头的存量红。
- **输出**：一句话 verdict（可合/卡点/未核实）＋ merge 执行（正门，核 verdict 链后才真合）。
- **谁在用**：成员轮次（ready/merge）、审查行流转。

### F6 证明"我是我、工具是正本"
- **回答的问题**：跑这条命令的人是谁？跑的是不是最新正本代码？装机对不对？
- **输入**：git config 身份、--as、评论署名（[baiX] 前缀/Agent 行/板行号反查）、文件哈希与仓内正本比对。
- **输出**：成员代号或响亮拒收；野副本自检失败即退出。
- **谁在用**：每条命令的入口（cli.py 身份门）、doctor/accept（装机验收）。

### F7 记账与自证一致
- **回答的问题**：各个副本、版本、镜像之间对不对得上？（注意：这个问题不回答任何业务问题，只回答"系统和它自己的记录是否一致"。）
- **输入/输出**：版本号递增、沿革注释、registry 镜像条目、基线 JSON、结论指纹、幂等键。
- **谁在用**：系统自己。这是纯负担功能——见 ④ 专节。

---

## ② 合并分析：同一功能被重复实现的地方

1. **「谁欠什么」被算了至少三遍**（F3＋F4 重叠）。义务派生在 derive 侧算一遍成 world 快照，teamlib 的 obligation 路由/呈现过滤（约 380 行）再算一遍，doorbell 的 compare_inbox 又算一遍差量，cmd_next 排序呈现时再过滤一遍。四处对"呈现/计数/可认领"的口径靠注释互相引用维持一致。
   **合并后**：一个义务视图函数——输入快照＋成员＋时刻，输出有序义务列表（每条带资格判定与呈现类别）；next、doorbell、claim 三个消费方只读它，不再各算。

2. **「我是谁」有四个实现**（F6）。schema.resolve_identity（评论署名三级反查，约 200 行正则与否决规则）、team.default_identity（git config 推断）、cli.identity_gate（形状门）、doorbell 的戳持有者推导。
   **合并后**：一个身份解析入口——显式 --as 优先，其余场景（评论署名反查）只服务审查归因一个用途，收成一个函数。

3. **「PR 能不能合」有三个实现**（F5）。teamlib.pr_ready_verdict（约 125 行）、cmd_ready（348 行，含取数与呈现）、cmd_merge 内的正门复核、加上范围外的 mergegate 路由。
   **合并后**：一个 verdict 函数吃 PR 事实 dict 出结论，ready 只呈现、merge 只执行。

4. **「做到哪了」记在三处**（F2 内部）。progress 文件（teamlib 约 150 行：validate/read/write/checkpoint）、note --next（一句话）、行 meta 里的 stage 字段，三者靠人手工同步。
   **合并后**：行内单一进度字段（stage/done/total/next 四件），progress 命令只是它的写入口，删掉独立进度文件这一层。

5. **「现在几点、这份数据多新」各算一份**（F1 内部）。freshness/snapshot_id 在 teamlib、doorbell 的 world_refresh_decision、schema 的板历史层各有实现，age 口径靠常量对齐。
   **合并后**：快照对象自带 (as_of, source, id) 三元组，消费方不重算。

6. **两套状态变更入口并存**（F2 内部）。给人用的 add/claim/done/gate 与给机器用的 `team command <ask|blocked|hold|ready|close|done|handoff|verdict|round>`（注册表最后一行）语义重叠，后者是为文员/巡查的机读调用另开的门。
   **合并后**：一套命令、一套参数；机读调用方用 --json 拿同一结果。

---

## ③ 每个抽象功能的现有代码量（估算，含共享段按主用途归属）

| 功能 | 行数（约） | 主要载体 |
|---|---|---|
| F1 记住现状 | 2,500 | schema.py 1356 ＋ teamlib 解析/戳段 ~700 ＋ team 读写板基建 ~450 |
| F2 改变状态 | 2,400 | team 写命令实现 ~1,900（add 400、claim/claim_ref 577、gate 257、done 280、progress 176、note/cancel/retype/correct-meta/escape/share/dispatch ~450）＋ teamlib 状态判据 ~500（blocked/unblocked、title_gate、supersede、idem、指纹） |
| F3 谁欠什么 | 1,100 | teamlib 义务路由/呈现 ~380 ＋ 额度/租约/间隔 ~280 ＋ claim 门（在 cmd_claim 内）~300 ＋ cli quota_check ~30 |
| F4 告诉醒来的人 | 1,750 | cmd_next 670 ＋ doorbell.py 692 ＋ thin_shell.py 377 |
| F5 PR 能不能合 | 750 | cmd_ready 348 ＋ cmd_merge 116 ＋ teamlib pr_ready_verdict ~125 ＋ rate_limit_verdict ~75 ＋ 取数 ~90 |
| F6 身份与正本 | 600 | schema 身份节 ~250 ＋ cli.py ~180 ＋ team 入口自检/doctor/accept ~170 |
| F7 记账自证 | 350 | 沿革与版本校验 ~60（物理行极少、字符极多，见④）＋ 指纹/幂等/closure 解析 ~290 |
| 命令注册表与分发 | 1,015 | team 注册表 ~190 ＋ cli.py 其余 ~175 ＋ team 入口/全局校验 ~650 |
| **合计** | **10,465** | 与实测总行数一致（±取整） |

team 内命令实现（cmd_*/_run_*）实测合计 3,894 行，其中最大的三块是 next 670、ready 348、add 400——全是"呈现＋取数＋判据"三层揉在一个函数里。

---

## ④ 疤痕与可整类删除清单（挂在抽象功能下）

### 挂在 F7（记账自证）——可整类删除
- **QUERY_SCHEMA_VER 沿革注释**：teamlib.py 第 51 行，**1 个物理行、6,194 字符**，塞了版本 24→60 共 37 个版本的变更史；render.py 文件头有平行一份（范围外文件，是同步点）。每次改判据必须：递增版本号＋改这两处沿革＋改 rules/registry.py 镜像条目＋跑 gates 基线重生成。四个同步点全是手工对齐，对齐失败就是矛盾（沿革文本里多处自述"与 main 撞号顺延"即对齐失败的记录）。
- **rules/registry.py 镜像**（范围外文件）：把代码里的常量/判据再手写一份登记表，本盘点范围内每个判据函数都背一句"出处见 rules.registry"的指针注释（teamlib/team 内约 250 处）。
- **gates/size_baseline.json ＋ comment_baseline.json**（范围外文件）：逐文件登记行数/注释数基线，任何增删行都要 --write-baseline 重同步；本范围内的影响是每次改代码多一道同步动作。
- **处理意见**：版本号只留当前值一个整数；沿革归 git log；registry 改为从代码生成或整表删除；基线改为总量上限一个数字。F7 删后约省 350 行本范围代码＋四个同步点全灭。

### 挂在 F3（谁欠什么）——换模型可整类删除
- **capability 猜词呈现层**（suspected 词表、capability_pending/relay_pending 单列、bai0_reason 用户面标记）：为"某些行不该被某人碰"这一件事，在机读 capability 之外又长出的第二、第三套表达，靠扫标题关键词猜。依附机制＝标题启发猜词。机读 capability 已落地（F3 本体），这一层整类可删。
- **广播行名册记账**（is_broadcast/roster/share/waive 一套，teamlib ~150 行＋cmd_share 81 行）：为"所有人都要看一眼"发明的名册与豁免流程。换成一条普通 decide 行＋默认裁定即可表达。
- **batch 批次账**（batch_ledger_path、batch_claim_block 等 ~80 行）：为批量落行开的旁路账本，与板面本身重复记账。

### 挂在 F2（改变状态）——旁路出口类，可随模型简化删除
- **escape**（双人确认的关行旁路）：只为"done 不了又关不掉的行"存在；若状态机允许 owner 直接 cancel 带理由，整类可删。
- **correct-meta**（订正通道，含 unmirrored-waiver）：只为"add 时字段写错不许改"存在；行字段可改＋留痕即可，整类可删。
- **handoff 命令**：只为平台风控拦停时打包现场存在，依附的是外部检查机制，不是业务功能。
- **--wait-until / --wait-evidence 残留 flag**：预期等待功能已在版本 43 删除，但 add/note 的注册表里仍声明这两个 flag——已删功能的残骸。
- **not-before / not-before-approved**（add/gate 两处）：等待功能删后换皮重生的"定时才可动"表达，与 blocked_by 指向承接行重复。
- **SPECIAL_TIER 与 bai0-reason**：为单个成员开的特殊口子（现仅剩唤醒间隔/租约档位＋落行必填理由），是"规则对一人例外"的疤痕类。

### 挂在 F4（告诉醒来的人）——可大幅简化
- **thin_shell.py 377 行**：整个模块只做"从仓里读模板正文、校验版本、带三戳交给唤醒轮"。模板若直接内嵌于定时任务正文或单一文件分发，此模块整类可删。
- **doorbell 的 world 刷新触发**（world_refresh_decision/trigger_world_refresh ~60 行）：为"快照过期时顺手重算 world"打的补丁，依附 derive 的离线快照模型；快照改现算后整类可删。

### 挂在 F5（PR 能不能合）——可简化
- **checks 403 替代核实**（pr_ready_verdict 内的 checks_fallback、stock_red 存量红差分）：为组织仓令牌缺 Checks 权限打的补丁，依附令牌权限缺口；权限补齐或改用 Actions runs 单一口径后可删大半。

---

## ⑤ 一句话总账

10,465 行里：真业务（F1 快照＋F2 状态机本体＋F3 义务判定核心）约 4,500 行即可表达；F4/F5 是呈现与外部适配，约 2,500 行里有近半是重复计算与补丁口径；F6/F7 约 950 行是纯负担与疤痕，应在重写时整类不带过去。
