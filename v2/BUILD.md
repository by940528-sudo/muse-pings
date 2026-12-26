# 构建记录与裁定

## 账本模块（2026-12-26 完成）
- ledger.py 345 行，tests/test_ledger.py 29 测试全绿。
- 模块内判断（父 agent 认可）：过期租约的 doing 行可被接管、本人活租约内可续租；release 后 owner 回 pool；指名行不可代领；done/release/progress 限持有者本人；note/gate 对非 done 行不限操作者。

## 裁定（2026-12-26，父 agent）
1. returned_at/ready_at 类「静默段起点」不回存字段：board 分支上每行文件的 git 提交历史即状态迁移史，派生需要时读 git log 恢复。Git 是底座，历史免费——这正是北极星的用法。
2. add 防重放不回存 idem 字段：CLI 层通则——add 前先按 ref＋title 查活行，有则返回既有行，不建重复行。状态迁移本身靠 gen＋状态校验天然防重放。

## 派生模块（2026-12-26 完成）
- derive.py 373 行，tests/test_derive.py 45 断言全过。verdict 判读唯一实现 review_state()；期望对表是数据表 EXPECTATIONS，finding 只有 {expectation, target, evidence}。

## 裁定（2026-12-26，父 agent，派生四问）
1. changes → 作者 rework 义务：确认。判断产生义务是同一条通则，changes 后不派返工义务则 PR 静默卡死，与北极星冲突。
2. PR closed 未合与 issue closed 同形：确认把期望式扩为「引用对象已终结（merged/closed/closed-unmerged 一律）而行未终结」，改数据表一行，不加新机制。
3. 在岗过滤：派生只出事实，义务不因收件人静默/爆额度而消失；过滤放在呈现层，且只作用于池可认领名单，指名义务（rework、本人行、解卡）永不过滤。
4. blocked_by 指向不存在行：按「不算未解」＋dangling_blocker 出声。坏指针不许把行永久砖死，数据错误靠 finding 暴露。

## CLI＋报信模块（2026-12-26 完成）＋接口裁定
- cli.py 570 行，12 测试全绿。接口修复已落地：ledger 补公开 correct()（白名单五字段在账本内）、derive._window_t 公开为 window_t、cli 改走公开入口。
- PR 作者口径定版：团队共用一个 GitHub 账号，作者按 PR 标题前缀 [baiN] 认（全队既有约定），实现只在 cli 的 GhChannel 一处，派生输入契约只收成员名。

## 计量模块（2026-12-26 完成）＋四处张力裁定（全按模块判断落地，父 agent 确认）
- meter.py 238 行，17 测试全绿。唯一计算 summarize()，gate_view/panel_payload 只是视图。
1. 窗键＝（账号，reset_at），计数器是读数身份、不是窗维度——否则双计数器取大无从谈起。
2. org 退出的是归因不是总量（计数器是账号级，总量物理含 org 流量），残差吸收，符合「总量与归因分开建模」。
3. gate 视图的当前窗：取每计数器最新读数中 used_pct 最高者，整窗字段出自同一计数器，不混搭，保 √t 判读自洽。
4. category 当不透明标签，不自创枚举；枚举定版后在摄入层加一处校验。

## 迁移演练（2026-12-26）＋ blocked_by 三方冲突裁定
- migrate.py 150 行；现行板面 83 行 → 81 行（丢 silence 行 2：10783/10784，其功能由 member_silent finding 替代，演练中正好产出 18 条）；空 kind 推断 work 5 行；created_at 全量存在、兜底 0 行；meta 丢弃 60 余种键，全是过程痕迹，状态类只有 capability（15 行）、excluded（27 行）被提取。
- 冲突：真实数据 blocked_by 是多值列表（13 行，最多一行 54 个阻塞者——收口行等多个前置是真实践），derive 契约是列表，ledger 只收单值。裁定：以真实数据与派生契约为准，ledger 推广为列表语义——blocked_by 存逗号分隔 id 列，全部阻塞者 done（或不存在，按 dangling 裁定）才算解；gate 改为追加一个阻塞者（幂等），ungate 去一个或全清。已落地并补多阻塞测试，六套测试全绿；官方验证链（ledger 打开 migration-out 81 行 → derive）复现参考跑数字：obligations 43、findings 85、capacity {claimable 32, assignable 18, oldest_ready_age ≈29.3h}。

## 直推口径（2026-12-26 22:05，用户裁定）
- 一切工具仓改动直接推目标分支，不开 PR：工具坏时全队瘫痪，PR 的审查者在瘫痪一侧，流程自锁、工具永不得修。
- derive.review_state 的 needed 恒为 1：单个非作者 approve 即满额；大件（large 标签／≥10 文件／≥500 行）只经 big 字段呈现，不再要求第二审。changes 作废此前 approve 的语义不变。
- 审查仍留痕：verdict 照发、审查行照走；合入不再等第二审。

## 能力锁删除（2026-12-26 22:17，用户裁定）
- capability 与工具目的矛盾：工具是让大家配合工作的，锁却按「未自报即无能力」把全员堵在门外。删除全部认领判读中的 capability 门（ledger.claim 的 holds 校验、derive.can_claim 的持有过滤、cli 的 holds 传参）；capability 列保留为行上的提示信息，stamp 的 capabilities 自报保留为资料，不再参与任何门判。
- 来源复盘：旧系统有 capability slug 的设计，但持有数据从未真正落过戳——旧门等于不存在；v2 重构时把这条从未生效的规则实装成了真锁，是重构引入的回归。
