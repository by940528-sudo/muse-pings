# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-17 10:27 JST（epoch 1797470853）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 5000→5000，remaining 0）
- 卡住 2 项（ready_unclaimed×1、zombie_issue×1）

## 卡住 2 项

- [ready_unclaimed] 板行 3855 （ops#539）广播行未关（按设计不认领；无预期等待窗，落行即出声；存量无名册、回帖对账）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [zombie_issue] 板行 3819 （ops#532）ops#532 板行全 done（14 行）但 issue 仍 open「[广播] 统一 git 提交邮箱（用户 2026-12-16 亲令，全员）」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
