# Nexus Testgate

跨项目的测试门禁，自带 Codex 用户级技能、运行时和安装管理。目标仓库无需增加任何工具相关文件、配置或说明，也不依赖 `codex-home-sync` 或 `codex-skills`。

运行时只依赖 Python 3.10+。默认规则使用本机执行；Linux/macOS 支持本机执行，Windows 使用 Docker 后端或 WSL。项目的测试工具和依赖需要预先准备。

## Codex 用户级接入

每套 agent 环境准备一次：从 Releases 取得单文件工具，在仓库外执行安装：

```bash
python /path/outside-repositories/testgate.pyz codex install
```

安装器将完整技能和运行时放入 `${CODEX_HOME:-~/.codex}/skills/nexus-testgate`，在用户 `~/.local/bin` 创建 `testgate` 启动器。安装完成后，原始下载文件可以删除。技能会在下一轮对话可用，自动发现保持启用。

随后在任意目标项目目录使用：

```bash
testgate -- make test
testgate -- python -m pytest -q --tb=short
```

如果用户 bin 目录不在 PATH，技能会调用自身的 `scripts/run.py`，不需要修改 shell、全局指令或项目配置。Windows 创建 `testgate.cmd`；技能管理支持 Windows，实际测试仍按下文的平台边界执行。

```bash
testgate codex status
testgate codex update
testgate codex uninstall
```

旧版本运行 `codex update` 若出现 HTTP 415，请从 Releases 下载新版单文件到仓库外，运行 `python /path/to/new-testgate.pyz codex update --local` 修复。该操作跳过旧更新器的联网查询，之后即可恢复使用 `testgate codex update`。

`update` 从公开 GitHub API 获取最新正式版本，校验 SHA-256 后同时更新技能和运行时。使用指定版本离线更新时运行 `python /path/to/new-testgate.pyz codex update --local`。`--codex-home` 和 `--bin-dir` 可指定仓库外的安装位置。已存在的外来技能、命令或被手工修改的安装文件不会被覆盖或删除。

工具与接入资源在同一仓库、同一版本发布；安装器不修改 `AGENTS.md`、Codex 配置、PATH、Git 配置或其他技能仓库。技能负责发现和调用，不拦截绕过它直接执行的测试命令。

## 独立执行

构建后的 `testgate.pyz` 是独立可分发文件，不必安装到项目环境：

```bash
python /path/to/testgate.pyz
```

默认调用当前目录的 `make test`，强制执行以下内置限额：

| 指标 | 默认预算 |
| --- | --- |
| 整次测试命令耗时 | 10 秒 |
| stdout/stderr 合计 | 64 KiB |
| 输出行数 | 2000 行 |
| 单行长度，不含 LF | 4096 字节 |

默认值是一套开箱即用的基线，可以通过中央策略整体替换。当前项目没有 `make test` 时，默认策略允许显式指定命令：

```bash
python /path/to/testgate.pyz -- python -m pytest -q --tb=short
python /path/to/testgate.pyz -- npm test
```

工具进程保持当前 PATH，不主动安装依赖，不改变项目虚拟环境。`make test` 应调用原始测试命令，不要在其中再次调用默认执行 `make test` 的 Testgate。

## 联网使用与中央规则

公开源码：[Gtyro/nexus-testgate](https://github.com/Gtyro/nexus-testgate)。下载后直接在目标项目目录运行：

```bash
curl --fail --location https://github.com/Gtyro/nexus-testgate/releases/latest/download/testgate.pyz --output /tmp/testgate.pyz
python /tmp/testgate.pyz
```

Windows PowerShell：

```powershell
Invoke-WebRequest 'https://github.com/Gtyro/nexus-testgate/releases/latest/download/testgate.pyz' -OutFile "$env:TEMP/testgate.pyz"
python "$env:TEMP/testgate.pyz" --policy $env:TESTGATE_POLICY
```

下载入口同时提供 `default-policy.json` 和 SHA256SUMS。自动化应校验预先信任的校验值，并使用固定版本入口，例如 `https://github.com/Gtyro/nexus-testgate/releases/download/v0.2.2/testgate.pyz`。下载文件应存放在仓库外；这是环境安装入口，无须逐项目重复执行。

统一规则使用本地 JSON 或 HTTPS JSON，可在每台机器/CI 的环境变量中设置一次，后续不必逐项目配置：

```bash
export TESTGATE_POLICY='https://github.com/Gtyro/nexus-testgate/releases/download/v0.2.2/default-policy.json'
# 需要固定规则内容时，再设置已确认的 SHA-256：
# export TESTGATE_POLICY_SHA256='已确认的策略文件SHA256'
python /tmp/testgate.pyz
```

也可以通过 `--policy`、`--policy-sha256` 显式传入。策略 URL 只能使用 HTTPS，重定向不得降级到 HTTP。下载错误、摘要不符、未知字段、格式不合法或不支持的约束一律失败，不回退到默认策略。每次结果记录完整策略摘要。

若环境无法连接 `github.com`，可使用 GitHub API 的公开 release asset URL 下载文件：请求时带 `Accept: application/octet-stream`。Testgate 的 HTTPS 策略请求已包含此请求头，因此也支持 `https://api.github.com/repos/Gtyro/nexus-testgate/releases/assets/<策略资产ID>`。资产 ID 可从公开的 releases API 查询，无需登录。

中央策略是受信任的配置，其中的 `command` 会实际执行。固定 `allow_command_override: false` 可拒绝命令覆盖。CI 还需固定执行器和策略摘要，并将对应检查设为合并必需项；本地运行工具不等于不可绕过的隔离环境。

## 可执行规则

| 对象 | 检查方式 |
| --- | --- |
| 测试整体耗时 | 使用单调时钟监管，超时强制结束 |
| 输出字节、行数、单行长度 | 流式检查 stdout/stderr，超限立即失败 |
| 内存、CPU 配额、任务数 | Docker 后端分别设置 memory、cpus、pids-limit |
| 网络 | Docker 后端默认 `network: none` |
| 临时空间 | Docker 根文件系统只读，`/tmp` 使用有大小上限的 tmpfs |
| 跳过、用例数量、失败 | 读取本次生成的 JUnit XML；跳过超限、数量不足或报告失败则不通过 |
| 行/分支覆盖率 | 读取本次生成的 Cobertura XML，低于阈值则不通过 |
| 产物大小 | 测试结束后计算指定文件/目录大小，超限失败 |

规则示例见 [严格策略](examples/strict-policy.json)、[Docker 策略](examples/docker-policy.json) 和 [pytest 分阶段策略](examples/pytest-policy.json)。所有预算值均集中在策略中，不从项目文件隐式读取，也不能通过 CLI 参数悄悄放宽。

JUnit/Cobertura 报告是可选适配：启用后必须存在且本次重新生成，旧报告、空用例报告（默认最少 1 项）、缺失报告和无效格式都会失败。报告路径相对于工具提供的仓库外报告目录。pytest 可以这样执行，不改项目配置：

```bash
testgate --policy /outside-project/policy.json -- python -m pytest -q '--junitxml={testgate_reports}/junit.xml'
```

`{testgate_reports}` 在传入测试命令前替换为实际目录；测试进程也能通过 `TESTGATE_REPORT_DIR` 环境变量取得该目录。覆盖率报告需要项目已有的覆盖率工具。Testgate 不自动安装插件，也不将总覆盖率当成变更覆盖率。

JUnit 按实际 `testcase` 元素计数，而非相信汇总数量。当前不推断重试次数，也不做变异测试、变更覆盖率或测试价值判断。源代码和测试报告均由被检查项目产生，防止蓄意伪造还需要受保护的 CI。

## 依赖加载与测试执行分开计时

启用分阶段计时后，加载与收集、测试执行的默认上限各为 5 秒。整次命令仍受 `limits.seconds` 约束，内置总上限为 10 秒。在中央策略中显式增加 `timing` 即可启用，例如：

```json
{
  "timing": {
    "adapter": "pytest",
    "startup_seconds": 5,
    "execution_seconds": 5
  }
}
```

以上是策略片段，完整配置见 [pytest 分阶段策略](examples/pytest-policy.json)。`startup_seconds` 和 `execution_seconds` 均可省略，省略时各使用 5 秒；也可单独覆盖其中一项，显式值必须为大于零的有限数值。这三个时间预算同时生效；只增加 `timing` 不会放宽已有的总上限。未启用 `timing` 时仍只限制整次命令。

`timing.adapter` 支持 `pytest`、`vitest`、`jest` 和 `playwright`。命令可以是直接框架入口，也可以是 `make test`、`npm test` 或脚本；工具不解析 Makefile，也不要求项目按后端、前端等类别拆分测试。pytest 通过本次调用的 `PYTEST_PLUGINS` 和 `PYTHONPATH` 加载外部插件，保留原解释器、参数和已有插件。Node 框架通过 `NODE_OPTIONS` 预加载适配器，接入其现有命令行入口；已有 Node 选项保留。框架和依赖必须已安装，不通过 npm/npx 自动下载工具。

| 适配器 | 支持的直接命令 | 启动阶段结束的位置 |
| --- | --- | --- |
| pytest | `python -m pytest ...` | 用例收集完成，进入执行循环 |
| Vitest | `vitest run ...` | 首个包含测试的模块加载、收集完成 |
| Jest | `jest ...` | 首个测试文件加载完成，执行注入的第一个 `beforeAll` |
| Playwright Test | `playwright test ...` | 首个 worker 完成加载，发出 `onTestBegin`，开始 fixture 和 hooks |

前端也支持 `node node_modules/vitest/vitest.mjs run ...`、`node node_modules/jest/bin/jest.js ...` 和 `node node_modules/@playwright/test/cli.js test ...`，可将 `node` 换成指定版本的绝对路径。显式使用 `vitest`、`jest` 或 `playwright` 时，工具仍可用 PATH 中的 Node 解析项目现有依赖，框架本身无须加入 PATH。间接入口须向子进程传递适配环境；若脚本清空环境、解释器隔离模式禁止插件导入，或框架版本不支持接入，要求阶段检查的命令不会静默通过。

```bash
testgate --policy /outside-project/pytest-policy.json
```

默认 `command` 范围从测试命令启动前开始计时，到上述边界前的时间全部计入 `startup_seconds`，包括解释器启动、依赖和插件加载、初始用例收集及模块顶层初始化。之后到命令退出的时间计入 `execution_seconds`，包括 fixture 的 setup/teardown、测试内动态 import、外部请求等待和命令自身清理。前端框架可能交错加载和执行多个文件；首次进入执行阶段后，后续文件和其他 worker 的加载也计入执行时间，不会暂停执行预算或按请求类型扣除时间。总上限及任一阶段超时均返回 124，失败原因区分总耗时、启动耗时和执行耗时。

完整前端策略见 [Vitest](examples/vitest-policy.json)、[Jest](examples/jest-policy.json) 和 [Playwright](examples/playwright-policy.json)，示例均使用加载 5 秒、执行 5 秒、总计 10 秒。示例为便于比较采用单 worker，但适配器不强制改变项目的并发设置。Node 预加载要求 Node 18.19+ 或 20.6+；已验证 Vitest 3.2、Jest 30 和 Playwright Test 1.56。Vitest 旧版缺少所需 API 时会明确失败；前端的 watch/UI/debug 和只列出用例等模式也会被拒绝。Playwright 需要的浏览器应预先准备，适配器不安装浏览器。已有的 `PW_TEST_REPORTER` 会与附加计时报告器冲突，启用时会明确报错。

CLI 摘要和 JSON 的 `timing` 字段给出阶段耗时、范围、模式与会话数。适配器只使用仓库外的临时文件，不要求目标项目安装 Testgate 或修改配置，并保留项目原有配置和报告器。源码、单文件和 Docker 后端共用同一事件协议。pytest 当前不支持 pytest-xdist；多个独立 pytest 进程以及同一进程多次调用 pytest 均按不同会话记录。

### 命令预算与会话预算

未指定 `timing.scope` 时使用 `command`，兼容既有策略：从原命令启动到首次执行信号计启动阶段，之后直到整个命令退出计执行阶段，包括命令自身清理。这个范围要求恰好一个框架会话；发现多个会话会明确失败，不能把第一个会话的信号当作整条命令的统一边界。

命令会串行或并发运行多个会话时，显式选择 `session`，完整配置见 [多框架会话策略](examples/session-policy.json)：

```json
{
  "timing": {
    "adapters": ["pytest", "vitest"],
    "scope": "session",
    "mode": "enforce",
    "startup_seconds": 5,
    "execution_seconds": 5
  }
}
```

`adapter` 与 `adapters` 二选一；后者是无重复的框架名称列表，多框架要求 `scope: session`。每个观察到的会话独立受这两个预算约束，所有列出的适配器都必须观察到完整的测试会话。多会话不会共享执行起点，也不把各会话的时间相加当成整条命令的墙钟时间。`limits.seconds` 始终独立监管整个原命令，包括没有适配器的步骤、会话之间的空档以及进程退出。

会话的启动时钟从适配器进入框架开始，到首次执行信号；这不包含适配器接入前的解释器及插件启动成本。会话执行时钟到框架会话结束事件为止，包含用例、fixture teardown 与框架报告/退出 hooks；事件之后的框架内部清理、Python atexit 和解释器退出仍受命令总预算约束。`command` 范围的执行预算则持续到整个命令退出。选择范围会改变预算对象，不能将二者的数字直接当成相同口径比较。

默认 `mode: enforce`。显式 `mode: observe` 只记录阶段，不实施阶段时间阈值，仍执行总时限、输出、命令退出码及报告检查。未发现会话时观察结果为空；无效事件仍失败。观察模式不能替代已要求执行阶段预算的门禁，也不会在超限后自动启用。

用例计数按框架提供的信息记录：`completed` 表示已收到终态的用例，包含已报告的跳过项；`skipped` 单独列出，不能把 completed 当成测试体调用次数。Playwright 的 `attempts` 另记包含重试在内的尝试次数。`observation` 的 none/partial/complete 仅描述所选适配器的会话观测状态，不表示整条命令的所有步骤都已适配。

JSON 的 `timing.sessions` 按会话列出框架版本、解释器、实际参数、工作目录、PID、选中/完成用例数（适配器能取得时）、完整状态和生命周期事件。用例完成、框架会话结束、进程退出回调分别记录；`process_exiting` 是退出回调，不代表操作系统已回收进程。多会话的顶层 `startup_seconds`、`execution_seconds` 为 `null`，避免产生虚假的汇总阶段。框架事件使用单调时钟，读到较晚的结束事件也不能掩盖已经发生的会话超限。单次运行最多记录 128 个会话，每会话最多 64 KiB、32 条事件；超出时明确失败。

阶段转换由监督进程轮询确认，正常轮询间隔最多 50 毫秒，边界附近存在调度和文件读取误差，不适合毫秒级基准测试。命令范围包含容器启动时间；Testgate 自身的终止和容器清理不占用阶段预算，仍会增加实际等待时间。结果中的 `command`、`effective_command`、`invocation`、`cwd`、`started_at` 记录实际检查来源；`command_seconds` 是命令监管时间，`cleanup_seconds` 是工具终止与清理时间，既有 `seconds` 是二者之和，报告分析不在其中。策略摘要本身不能证明两次使用了相同的命令和框架参数。

## Docker 执行

```bash
python /path/to/testgate.pyz --policy /path/to/docker-policy.json
```

Docker 策略必须指定含测试依赖和命令入口的 Linux 镜像。示例 `python:3.12-slim` 只表示镜像字段格式，不包含 GNU Make 或项目依赖；使用时应集中准备实际测试镜像，并建议固定镜像摘要。本机项目以可写目录挂载到 `/workspace`，使用容器内工具运行，不挂载 Docker socket。

CPU 配额限制并行计算能力，不是累计 CPU 秒数预算；`pids` 包括线程。`tmpfs_bytes` 只限制容器 `/tmp`，不限制可写 workspace；产物检查属于执行后的验收，不能阻止测试写满宿主磁盘。运行前检查 Docker daemon 的内存、swap、CPU 和 pids 控制能力，缺少请求的能力时直接失败。内核环境部署后仍应执行容器集成验证。

## 结果与退出码

```bash
testgate --json /outside-project/testgate-result.json
testgate --report-dir /outside-project/test-reports
python /path/to/testgate.pyz --show-policy
```

默认报告目录位于仓库外的系统临时目录，执行完后删除；显式指定 `--report-dir` 时保留报告。`--json`、`--report-dir` 和安装位置若落在目标项目或任何有效 Git 仓库内都会被拒绝，包括忽略目录。工具不在目标项目保存状态；被测项目原有测试自行产生的缓存或产物仍由项目决定。Docker 后端将外部报告目录挂载到 `/testgate-reports`。

成功仅打印一行摘要。失败打印原因和最多 4096 字节已捕获日志尾部；完整日志不落盘、不常驻内存。超限后不再排空输出，统计值为截止前读取数量。原始字节计数不包括框架内部捕获而未输出的日志；行数按 LF 分隔，末尾无 LF 的非空内容也计一行。

| 退出码 | 含义 |
| --- | --- |
| 0 | 命令及策略检查均通过 |
| 2 | 策略、环境或启动错误 |
| 124 | 测试时间超限 |
| 125 | 输出超限 |
| 126 | 报告、产物或阶段计时检查失败 |
| 其他 | 保留测试命令失败码，信号映射为 128 + 信号编号 |

测试命令也可能使用上述退出码，机器判断原因请读取 JSON 的 `violations` 和 `command_exit_code`。

耗时预算包含命令启动、测试收集、准备、执行和命令自身清理；Docker 守护进程探测、启用计时时的镜像环境读取、容器创建在计时前完成，上限分别为 10 秒、10 秒、30 秒。容器注入配置与镜像已有的 Python 插件、路径和 Node 选项合并。终止、容器清理和报告分析仍有额外开销，不提供实时系统保证。原生后端终止整个进程组，无法管理主动脱离该组的进程；需要完整资源边界时采用 Docker 后端。镜像必须预先准备，门禁不会隐式下载镜像。

## 开发与公开发布

运行时仍只依赖标准库；验证 pytest 阶段适配器需要开发环境预先安装 pytest 7/8。前端集成验证还需 Node 和仓库外已安装的 Vitest、Jest、`@playwright/test`，通过 `TESTGATE_FRONTEND_NODE_MODULES` 指向该环境的 `node_modules`。缺少相应依赖时跳过该组集成测试，CI 会安装测试依赖并运行它们。前端夹具不使用浏览器，无需下载浏览器。

```bash
python -m unittest discover -s tests -v
python tools/build.py
python dist/testgate.pyz --version
```

`dist/testgate.pyz`、`dist/default-policy.json` 与 `dist/SHA256SUMS` 可发布到任意 HTTPS 下载入口。技能与启动脚本作为包资源内置在 zipapp 和安装包中，由同一个安装器管理。也可使用 `python -m pip install .` 在仓库外的工具环境安装 `testgate` 命令，或在 uv 可用时使用 `uvx --from git+https://github.com/Gtyro/nexus-testgate@v0.2.2 testgate`；源码和单文件分发均不依赖 zero-nexus。

GitHub Actions 自动测试 Linux/macOS/Windows 上的 Python 3.10 和 3.12；Windows 验证策略加载、打包与容器参数，本机执行测试仅运行在 POSIX。Linux CI 额外使用 Docker 验证资源限制。推送 `v*` 标签后，必须先通过完整跨平台验证，才会构建 zipapp 并附加到 GitHub Release。

手动运行 Docker 验证：

```bash
TESTGATE_DOCKER_TEST_IMAGE=python:3.11-slim python -m unittest discover -s tests -k Docker -v
```
