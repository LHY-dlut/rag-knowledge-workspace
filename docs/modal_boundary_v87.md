# v1.87 候选：资料缺项命题不得跨类别放行

## 故障复现

v1.84 开启的“不得升级”规则仅阻止原文较弱、答案却出现 `asserted` 或 `fact`，以及任一侧为 `undetermined`。
因此，答案分类为 `document_limitation`（“根据资料，维修完成期限未规定”）、原文分类为 `asserted`
（“维修完成期限为七天”）时，若上游语义模型错误返回五项 `preserved`，后端的类别门仍会放行。
本版新增的 `test_explicit_document_limitation_cannot_be_inferred_from_asserted_fact` 在修改前实际失败：
预期 `modality_preserved=False`，实际为 `True`。

## 修改

- `app/schemas.py::_no_upgrade_preserved`：任一侧包含 `document_limitation` 时，类别集合必须严格相等。
- `app/atomic_scope.py::review_atomic_scope`：在真实模型使用的逐谓词类别门上应用同一条规则。
- 原文和答案都明确表达同一资料缺项时继续允许；具体主体、属性、来源、引用和语义五项核验照常执行。

这只是堵住一个确定的跨类别漏洞，不把“提到未规定”当作充分证据，也不替代模型的主体、属性和事实蕴含判断。
其他如 `planned → permission` 的转换仍沿用旧规则，不能宣称完整模态蕴含已经建模。

## 本地回归与待验收

- 定向 53 项通过；全量本地 749 项通过、21 项真实双库集成跳过；Ruff 检查与格式检查通过。
- 反例、同类明确未规定的正例、默认放宽的既有正例、五项拒绝门与 v1.86 年份规则共同覆盖。
- 本版真实双库、少量真实模型限定回答、演示与连续 24 小时稳定性观察需要各自的新证据，不能继承 v1.86 或更早的通过记录。
