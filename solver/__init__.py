"""巷味旅行 P0 路线求解器。

本包只包含可离线测试的纯计算逻辑与文件缓存；不依赖 Flask/Dify。
policyVersion 9：参考值作为软时间窗，不产出确定开放/闭馆判定。
"""

POLICY_VERSION = 9
