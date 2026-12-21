---
name: bug-fix
description: 系统化定位、修复并验证代码缺陷
version: 1.0.1
triggers: [bug, 修复, 报错, 错误, error, fail, 测试失败]
roles: [coder, reviewer]
allowedTools: [read_file, write_file, edit_file, glob, grep, shell]
permissions: [read, write, dangerous]
---
# Bug Fix Workflow

1. 复现问题并读取相关错误信息。
2. 使用 grep、glob 和 read_file 定位根因，不做无依据修改。
3. 优先做最小修改，避免重写无关文件。
4. 修改后重新运行测试或验证命令。
5. 若验证失败，根据真实错误继续修复；达到限制仍未通过时安全停止并保留日志。
6. 修复完成后输出变更文件、验证结果和仍存在的风险。
