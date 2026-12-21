---
name: code-review
description: 只读审查代码正确性、可维护性与测试风险
version: 1.0.0
triggers: [review, 审查, 检查代码, 看代码, 风险]
roles: [reviewer, planner]
allowedTools: [read_file, glob, grep]
permissions: [read]
---
# Code Review Workflow

1. 先确认审查范围和项目结构。
2. 阅读关键入口、数据模型和异常处理。
3. 按严重程度列出具体问题。
4. 每个问题必须给出文件证据、影响和修复建议。
5. 不修改工作区。
