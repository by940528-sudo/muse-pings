# 现行裁定

- 状态迁移史不回存字段：board 分支每行文件的 git 提交历史
  即迁移史，派生需要时读 git log 恢复。
- add 防重放不回存 idem 字段：add 前按 ref＋title 查活行，
  有则返回既有行；状态迁移靠 gen＋状态校验防重放。
- changes 产生作者 rework 义务；PR closed 未合与 issue
  closed 同形，引用对象已终结而行未终结即出 finding。
- 在岗过滤只在呈现层、只作用于池可认领名单；指名义务
  （rework、本人行、解卡）永不过滤。
- blocked_by 指向不存在行：不算未解，另出 dangling_blocker
  finding。blocked_by 是多值列表，全部阻塞者 done（或不
  存在）才算解；gate 追加一个（幂等），ungate 去一个或全清。
- PR 作者按标题前缀 [baiN] 认（团队共用一个 GitHub 账号），
  实现只在 cli 的 GhChannel 一处。
- 计量窗键＝（账号，reset_at）；计数器是读数身份不是窗维度。
  org 退出的是归因不是总量，残差吸收。gate 视图当前窗取每
  计数器最新读数中 used_pct 最高者，整窗字段出自同一计数器。
  category 当不透明标签，不自创枚举。
- 一切工具仓改动直接推目标分支，不开 PR。derive.review_state
  的 needed 恒为 1；大件只经 big 字段呈现。changes 作废此前
  approve 的语义不变。
- capability 是行上的提示信息，stamp 自报保留为资料，
  不参与任何认领门判。
- claim 额度门只拦从池认领新活；指名行、在办续租超线放行，
  租约过期回池仍拦。
