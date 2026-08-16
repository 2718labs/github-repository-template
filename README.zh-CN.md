# 2718lab GitHub 仓库模板

[English](README.md) | [简体中文](README.zh-CN.md)

这是用于确定性生成受治理 2718labs 仓库的源仓库。计划公开身份为
[`2718labs/github-repository-template`](https://github.com/2718labs/github-repository-template)。

## 状态

实现严格按已评审的阶段计划推进。本地生成证据不代表远程公开仓库、设置、应用或发布已经配置完成。

## 项目类型

- **Python**：`src` 布局、uv 锁文件、pytest、Ruff、Pyright 与构建配置。
- **AstrBot**：插件元数据、配置 schema 校验、框架桩测试与 AGPL 约束。
- **Node**：pnpm、TypeScript、ESLint、Vitest 与冻结锁文件。
- **Web**：继承 Node，并增加 Vite、React、无障碍默认界面和按需 Playwright 冒烟测试。

## 默认值与扩展包

生成时必须明确选择项目类型。默认许可证是 AGPL-3.0-only；Automation Max 与 Fun Pack 默认
启用。Fun Pack 仅提供建议，不得获得合并、发布、安全或仓库管理权限。

## 离线生成

在依赖已经同步的干净检出中，可先预览并在不修改远程状态的前提下生成：

```text
.venv/Scripts/python.exe tools/init.py --help
.venv/Scripts/python.exe tools/init.py --dry-run --profile python --repository-name example-project --year 2026
```

POSIX 系统使用 `.venv/bin/python`。选择全新的空目标前，必须检查精确文件计划。

## 远程计划安全

远程配置严格区分 plan 与 apply。plan 不产生远程写入；后续 apply 必须绑定已评审计划哈希、明确
目标、当前远程状态和保留回执。破坏性清理、计费变更、应用安装、发布以及意外漂移均不属于普通
apply。

## 外部应用

生成内容可以描述外部 GitHub App、请求权限和安装链接，但只有管理员安装且独立权限检查通过后，
应用才算激活。模板不会购买服务，也不会用浏览器自动化伪装安装完成。

## 验证

使用已检入环境执行检查，随后审查范围和状态：

```text
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check .
.venv/Scripts/pyright.exe
git diff --check
git status --short
```

无法执行的平台或远程检查必须精确分类，不能把聚焦通过夸大为完整验收。

## 许可证规则

生成仓库默认使用 AGPL-3.0-only；兼容时可显式选择 MIT 或 Apache-2.0。若 AstrBot 项目内嵌或
派生了非平凡核心代码，则必须保持 AGPL-3.0-only。官方许可证文本只能逐字节复制，不能改写。
本仓库条款见 [LICENSE](LICENSE)。

## 设计与计划

- [已批准设计](docs/superpowers/specs/2026-08-16-2718lab-github-repository-template-design.md)
- [Phase 1 生成器核心](docs/superpowers/plans/2026-08-16-2718lab-template-phase-1-generator-core.md)
- [Phase 2 蓝图与项目类型](docs/superpowers/plans/2026-08-16-2718lab-template-phase-2-blueprints-profiles.md)
- [Phase 3 治理与远程](docs/superpowers/plans/2026-08-16-2718lab-template-phase-3-governance-remote.md)
- [Phase 4 自动化与发布](docs/superpowers/plans/2026-08-16-2718lab-template-phase-4-automation-release-fun.md)
- [Phase 5 验收与公开](docs/superpowers/plans/2026-08-16-2718lab-template-phase-5-acceptance-publication.md)

## 治理、安全与支持

贡献和决策规则见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [GOVERNANCE.md](GOVERNANCE.md)。漏洞
只能按 [SECURITY.md](SECURITY.md) 私密提交；使用支持边界见 [SUPPORT.md](SUPPORT.md)。
