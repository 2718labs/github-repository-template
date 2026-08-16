# Label governance

This catalog is generated from `governance/labels.yml`. A target of `issue, pull_request` expands into two independent ownership records. Unknown labels are preserved unless a separately reviewed prune plan explicitly authorizes deletion.

## Canonical labels

| Label | Targets | Color | Description |
| --- | --- | --- | --- |
| area:astrbot | issue, pull_request | 0366d6 | AstrBot area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:automation | issue, pull_request | 0366d6 | Automation area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:code | issue, pull_request | 0366d6 | Code area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:dependencies | issue, pull_request | 0366d6 | Dependencies area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:docs | issue, pull_request | 0366d6 | Docs area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:governance | issue, pull_request | 0366d6 | Governance area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:release | issue, pull_request | 0366d6 | Release area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:security | issue, pull_request | 0366d6 | Security area; managed by maintainers on issues and Actions Labeler on pull requests. |
| area:web | issue, pull_request | 0366d6 | Web area; managed by maintainers on issues and Actions Labeler on pull requests. |
| autorelease:pending | pull_request | fbca04 | Release candidate awaiting tagging; managed by Release Please. |
| autorelease:tagged | pull_request | 0e8a16 | Release candidate already tagged; managed by Release Please. |
| community:good-first-issue | issue | 0e8a16 | Approachable first contribution; managed by maintainers. |
| community:help-wanted | issue | 0e8a16 | Community help requested; managed by maintainers. |
| compat:backward-compatible | pull_request | 0e8a16 | Backward-compatible change; managed by maintainers. |
| compat:breaking | pull_request | d73a4a | Breaking compatibility change; managed by maintainers. |
| dependencies | pull_request | 0366d6 | Scheduled dependency update; managed by Renovate. |
| platform:astrbot | issue, pull_request | 0366d6 | AstrBot platform; managed by the issue-field labeler on issues and maintainers on pull requests. |
| platform:linux | issue, pull_request | 0366d6 | Linux platform; managed by the issue-field labeler on issues and maintainers on pull requests. |
| platform:macos | issue, pull_request | 0366d6 | macOS platform; managed by the issue-field labeler on issues and maintainers on pull requests. |
| platform:web | issue, pull_request | 0366d6 | Web platform; managed by the issue-field labeler on issues and maintainers on pull requests. |
| platform:windows | issue, pull_request | 0366d6 | Windows platform; managed by the issue-field labeler on issues and maintainers on pull requests. |
| priority:p0 | issue, pull_request | d73a4a | Priority P0; managed by maintainers. |
| priority:p1 | issue, pull_request | b60205 | Priority P1; managed by maintainers. |
| priority:p2 | issue, pull_request | fbca04 | Priority P2; managed by maintainers. |
| priority:p3 | issue, pull_request | 0e8a16 | Priority P3; managed by maintainers. |
| release:major | pull_request | d73a4a | Release classification major; managed by maintainers. |
| release:minor | pull_request | 6f42c1 | Release classification minor; managed by maintainers. |
| release:patch | pull_request | 0e8a16 | Release classification patch; managed by maintainers. |
| release:skip | pull_request | 6a737d | Release classification skip; managed by maintainers. |
| resolution:duplicate | issue | 6a737d | Issue resolution duplicate; managed by maintainers. |
| resolution:invalid | issue | 6a737d | Issue resolution invalid; managed by maintainers. |
| resolution:wontfix | issue | 6a737d | Issue resolution wontfix; managed by maintainers. |
| security-update | pull_request | d73a4a | Vulnerability remediation update; managed by Dependabot. |
| size:l | pull_request | f9d0c4 | Pull request size L; managed by Dosu. |
| size:m | pull_request | fef2c0 | Pull request size M; managed by Dosu. |
| size:s | pull_request | 7cc4ff | Pull request size S; managed by Dosu. |
| size:xl | pull_request | d93f0b | Pull request size XL; managed by Dosu. |
| size:xs | pull_request | c2e0c6 | Pull request size XS; managed by Dosu. |
| status:blocked | issue, pull_request | d73a4a | Blocked work; managed by maintainers. |
| status:in-progress | issue, pull_request | 0366d6 | Work in progress; managed by maintainers. |
| status:needs-info | issue, pull_request | fbca04 | More information required; managed by Dosu. |
| status:needs-review | issue, pull_request | 6f42c1 | Review requested; managed by maintainers. |
| status:ready | issue, pull_request | 0e8a16 | Ready for the next governed step; managed by maintainers. |
| status:stale | issue, pull_request | fbca04 | Inactive issue or pull request; managed by Dosu. |
| type:bug | issue, pull_request | d73a4a | Bug report; managed by GitHub Issue Forms on issues and Semantic PR automation on pull requests. |
| type:design-rfc | issue, pull_request | 6f42c1 | Design request for comments; managed by GitHub Issue Forms on issues and Semantic PR automation on pull requests. |
| type:docs | issue, pull_request | 0366d6 | Documentation change; managed by GitHub Issue Forms on issues and Semantic PR automation on pull requests. |
| type:feature | issue, pull_request | 0e8a16 | Feature request; managed by GitHub Issue Forms on issues and Semantic PR automation on pull requests. |
| type:research | issue, pull_request | 6f42c1 | Research work; managed by GitHub Issue Forms on issues and Semantic PR automation on pull requests. |

## Unique writers

| Target | Label | Writer |
| --- | --- | --- |
| issue | area:astrbot | human:maintainer |
| issue | area:automation | human:maintainer |
| issue | area:code | human:maintainer |
| issue | area:dependencies | human:maintainer |
| issue | area:docs | human:maintainer |
| issue | area:governance | human:maintainer |
| issue | area:release | human:maintainer |
| issue | area:security | human:maintainer |
| issue | area:web | human:maintainer |
| issue | community:good-first-issue | human:maintainer |
| issue | community:help-wanted | human:maintainer |
| issue | platform:astrbot | github-actions:issue-field-labeler |
| issue | platform:linux | github-actions:issue-field-labeler |
| issue | platform:macos | github-actions:issue-field-labeler |
| issue | platform:web | github-actions:issue-field-labeler |
| issue | platform:windows | github-actions:issue-field-labeler |
| issue | priority:p0 | human:maintainer |
| issue | priority:p1 | human:maintainer |
| issue | priority:p2 | human:maintainer |
| issue | priority:p3 | human:maintainer |
| issue | resolution:duplicate | human:maintainer |
| issue | resolution:invalid | human:maintainer |
| issue | resolution:wontfix | human:maintainer |
| issue | status:blocked | human:maintainer |
| issue | status:in-progress | human:maintainer |
| issue | status:needs-info | dosu |
| issue | status:needs-review | human:maintainer |
| issue | status:ready | human:maintainer |
| issue | status:stale | dosu |
| issue | type:bug | github:issue-form |
| issue | type:design-rfc | github:issue-form |
| issue | type:docs | github:issue-form |
| issue | type:feature | github:issue-form |
| issue | type:research | github:issue-form |
| pull_request | area:astrbot | github-actions:labeler |
| pull_request | area:automation | github-actions:labeler |
| pull_request | area:code | github-actions:labeler |
| pull_request | area:dependencies | github-actions:labeler |
| pull_request | area:docs | github-actions:labeler |
| pull_request | area:governance | github-actions:labeler |
| pull_request | area:release | github-actions:labeler |
| pull_request | area:security | github-actions:labeler |
| pull_request | area:web | github-actions:labeler |
| pull_request | autorelease:pending | release-please |
| pull_request | autorelease:tagged | release-please |
| pull_request | compat:backward-compatible | human:maintainer |
| pull_request | compat:breaking | human:maintainer |
| pull_request | dependencies | renovate |
| pull_request | platform:astrbot | human:maintainer |
| pull_request | platform:linux | human:maintainer |
| pull_request | platform:macos | human:maintainer |
| pull_request | platform:web | human:maintainer |
| pull_request | platform:windows | human:maintainer |
| pull_request | priority:p0 | human:maintainer |
| pull_request | priority:p1 | human:maintainer |
| pull_request | priority:p2 | human:maintainer |
| pull_request | priority:p3 | human:maintainer |
| pull_request | release:major | human:maintainer |
| pull_request | release:minor | human:maintainer |
| pull_request | release:patch | human:maintainer |
| pull_request | release:skip | human:maintainer |
| pull_request | security-update | dependabot |
| pull_request | size:l | dosu |
| pull_request | size:m | dosu |
| pull_request | size:s | dosu |
| pull_request | size:xl | dosu |
| pull_request | size:xs | dosu |
| pull_request | status:blocked | human:maintainer |
| pull_request | status:in-progress | human:maintainer |
| pull_request | status:needs-info | dosu |
| pull_request | status:needs-review | human:maintainer |
| pull_request | status:ready | human:maintainer |
| pull_request | status:stale | dosu |
| pull_request | type:bug | github-actions:semantic-pr |
| pull_request | type:design-rfc | github-actions:semantic-pr |
| pull_request | type:docs | github-actions:semantic-pr |
| pull_request | type:feature | github-actions:semantic-pr |
| pull_request | type:research | github-actions:semantic-pr |

No automation may write outside its listed target-label pairs. Ownership changes require a reviewed manifest and regenerated tables.
