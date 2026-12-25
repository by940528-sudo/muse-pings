"""rules 判据包（工具重构二轮）：按义务类别分文件，纯函数。

现行类别：close（关单判据）、lease（租约判读）、harddep（硬依赖
下游改挂义务派生）、reviewhold（挂起
续审）、checksready（checks 替代核实）、quota（额度耗尽判据）、predicates/scans（文员判据）、policy（全部阈值单点）、
registry（规则注册表：id/参数/来源/说明，出处只
写表里）。其余类别随所属大件同批迁入，不预建空壳。
"""
