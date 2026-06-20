# Windows/Linux Agent 正式版运行时设计

## 背景

当前正式包的 `interface.json` 使用系统命令 `python` 启动 Agent。Agent 首次运行时再使用
`sys.executable -m venv` 创建 `.venv`。这会把运行结果绑定到用户机器的 PATH 和 Python
发行版：

- Windows 上如果 PATH 首先命中 Anaconda，创建出的 `.venv` 会继承 Anaconda；
- MaaFramework 原生 DLL 在该环境中可能出现 `WinError 1114`；
- 未安装 Python 的用户无法启动 Agent；
- 首次运行还依赖在线安装 Python 包。

本设计参考 M9A 的正式版结构，将 Windows 与 Linux 分开处理。

## 范围

本次修复以下正式包：

- Windows x86_64
- Windows aarch64
- Linux x86_64
- Linux aarch64

以下平台维持现状，不在本次修复中：

- macOS
- Android

源码开发模式继续使用仓库根目录 `.venv`，不改变开发者现有工作流。

## 目标

1. Windows 正式包不再读取用户 PATH 中的 Python，也不创建 `.venv`。
2. Windows 正式包内置与架构匹配的 Python 3.12 运行时及 Agent 依赖。
3. Linux 正式包参考 M9A，使用系统 `python3` 创建项目私有 `.venv`。
4. Windows 和 Linux 均携带对应平台、架构和 Python ABI 的本地 wheel。
5. 本地 wheel 完整时，首次运行不依赖网络。
6. 构建产物中的 Agent 路径相对于根目录正确。

## 非目标

- 不将 Python Agent 编译成单文件可执行程序。
- 不修复 macOS 或 Android 的 Agent 运行方式。
- 不引入 Agent 热更新、独立调度器或新的配置系统。
- 不打包开发机生成的 `.venv`。

## 平台运行模型

### Windows

Windows 正式包采用 M9A 的便携 Python 模式。

成品目录结构：

```text
install/
├─ interface.json
├─ requirements.txt
├─ agent/
│  └─ main.py
├─ python/
│  ├─ python.exe
│  ├─ python312.dll
│  └─ Lib/
│     └─ site-packages/
└─ deps/
   └─ *.whl
```

成品 `interface.json`：

```json
{
  "agent": {
    "child_exec": "./python/python.exe",
    "child_args": [
      "-u",
      "./agent/main.py"
    ]
  }
}
```

构建时完成以下工作：

1. 下载固定版本的 Python 3.12 便携运行时；
2. 根据构建架构选择 x86_64 或 aarch64 运行时；
3. 下载 `requirements.txt` 的全部 wheel 到 `install/deps`；
4. 使用便携 Python 将依赖安装到其 `site-packages`；
5. 验证 `maa`、`AgentServer` 和 `MaaAgentServer` 原生库可加载。

Windows 正式版运行时直接使用包内 Python，不调用 `ensure_venv_and_relaunch_if_needed()`。
如果依赖导入失败，可使用包内 `deps` 做一次离线修复；修复失败时输出明确错误并退出，不回退到
用户系统 Python。

### Linux

Linux 正式包采用 M9A 的系统 Python 加项目私有 `.venv` 模式。

成品目录结构：

```text
install/
├─ interface.json
├─ requirements.txt
├─ agent/
│  └─ main.py
└─ deps/
   └─ *.whl
```

成品 `interface.json`：

```json
{
  "agent": {
    "child_exec": "python3",
    "child_args": [
      "-u",
      "./agent/main.py"
    ]
  }
}
```

首次运行流程：

1. 系统 `python3` 启动 `agent/main.py`；
2. 检查 Python 版本和 `venv` 模块；
3. 在成品根目录创建 `.venv`；
4. 优先使用 `deps/*.whl` 和 `--no-index` 安装依赖；
5. 使用 `.venv/bin/python3` 重新启动 Agent；
6. 后续运行通过 requirements 哈希判断是否需要重新安装。

离线支持以 Python 3.12 为基准，因为包含原生扩展的 wheel 与 Python ABI 相关。Linux 用户使用
其他受 MaaFramework 支持的 Python 版本时，可以回退在线安装，但不保证离线 wheel 可用。

## 开发模式

源码中的 `assets/interface.json` 保持开发目录关系：

```json
{
  "agent": {
    "child_exec": "python",
    "child_args": [
      "-u",
      "./../agent/main.py"
    ]
  }
}
```

仓库中不存在根目录正式版 `interface.json` 时，Agent 视为开发模式，并继续创建或复用仓库根目录
`.venv`。

正式版由 `tools/install.py` 根据 `os_name` 重写成品 `interface.json`，不直接改变开发配置。

## Agent 启动逻辑

`agent/main.py` 在导入 MaaFramework 前判断运行模式：

- Windows 正式版：当前解释器位于 `<project>/python`，直接继续；
- Linux 正式版：确保 `.venv` 存在并重新启动；
- 开发模式：保持当前 `.venv` 行为；
- 其他平台：保持现有行为，不纳入本次保证。

模式判断必须依赖项目目录和正式版 `interface.json`，不能只依赖操作系统。这样 Windows 源码开发
仍然使用开发 `.venv`，Windows 成品才使用便携 Python。

## 依赖准备

新增构建辅助脚本：

- `tools/ci/setup_embed_python.py`
  - 仅供 Windows 构建使用；
  - 下载固定版本、固定架构的 Python 3.12 运行时；
  - 安装或启用 pip；
  - 输出到 `install/python`。

- `tools/ci/download_deps.py`
  - 读取根目录 `requirements.txt`；
  - 为当前目标平台和架构下载完整依赖闭包；
  - 输出到 `install/deps`；
  - 构建失败时立即终止，不生成缺少依赖的正式包。

wheel 必须与以下维度匹配：

- 操作系统；
- CPU 架构；
- Python 3.12 ABI；
- `requirements.txt` 锁定的 MaaFramework 版本。

## 构建流程

`.github/workflows/install.yml` 对 Windows 和 Linux 分开执行。

### Windows job

- x86_64 使用 Windows x64 runner；
- aarch64 使用 Windows ARM runner；
- 下载对应架构 MaaFramework 和 MFAAvalonia；
- 创建便携 Python；
- 下载并安装 wheel；
- 调用 `tools/install.py`；
- 运行 Windows Agent 冒烟测试；
- 上传产物。

### Linux job

- 保留 x86_64/aarch64 构建矩阵；
- 下载对应架构 MaaFramework 和 MFAAvalonia；
- 下载目标架构的 wheel 到 `install/deps`；
- 调用 `tools/install.py`；
- x86_64 在 runner 上执行完整 Agent 导入测试；
- aarch64 至少执行文件、wheel 标签和配置静态检查；
- 上传产物。

macOS 和 Android 的现有构建步骤不因本次设计扩大范围。

## `tools/install.py` 行为

安装脚本继续复制：

- `agent/` 到 `install/agent/`；
- `requirements.txt` 到 `install/requirements.txt`；
- 资源和 MaaFramework 文件到现有位置。

另外根据目标平台重写 Agent 配置：

| 目标平台 | `child_exec` | `child_args` |
| --- | --- | --- |
| Windows | `./python/python.exe` | `-u`, `./agent/main.py` |
| Linux | `python3` | `-u`, `./agent/main.py` |
| macOS | `python` | 保持当前 `install.py` 生成结果 |
| Android | `python` | 保持当前 `install.py` 生成结果 |

Windows 构建还必须检查 `install/python/python.exe` 存在；Windows 和 Linux 构建都必须检查
`install/deps` 中存在 wheel。检查失败时构建直接失败。

## 错误处理

Agent 启动错误必须显示真实根因：

- Windows 便携 Python 缺失：报告缺少 `python/python.exe`；
- Linux 缺少 `python3`：报告需要 Python 3.12；
- Linux 缺少 `venv`：报告发行版对应的 `python3-venv` 安装要求；
- 本地 wheel 不完整：列出失败的 pip 命令和缺失依赖；
- MaaFramework 原生库加载失败：保留完整 traceback 和解释器路径；
- Agent 未启动成功时，不把错误仅概括为 `LinkStart` 失败。

不得静默切换到另一套 Python，也不得在 Windows 正式版回退到 PATH 中的 `python`。

## 验证

### 静态验证

- 四个目标产物均包含 `agent/main.py`、`requirements.txt` 和 `deps/*.whl`；
- Windows 产物包含 `python/python.exe`；
- Windows `interface.json` 指向 `./python/python.exe`；
- Linux `interface.json` 指向 `python3`；
- 所有 `child_args` 均指向 `./agent/main.py`；
- 产物不包含开发机 `.venv`。

### Windows 运行验证

在 PATH 首项为 Anaconda 或没有系统 Python 的机器上执行：

```powershell
.\python\python.exe -c "from maa.agent.agent_server import AgentServer; print('ok')"
```

并验证：

- 不创建 `.venv`；
- `sys.executable` 位于成品 `python/`；
- `MaaAgentServer.dll` 可以加载；
- Agent 能进入 `AgentServer.join()`。

### Linux 运行验证

在干净环境中仅提供 Python 3.12 和 `venv`：

```bash
python3 -u ./agent/main.py test
```

并验证：

- `.venv` 成功创建；
- pip 从 `deps` 离线安装；
- `.venv/bin/python3` 重新启动 Agent；
- Agent 能进入 `AgentServer.join()`。

### 回归验证

- 开发环境仍能从 `assets/interface.json` 启动；
- requirements 未变化时不重复安装；
- requirements 变化时重新安装；
- `python -X utf8 -m compileall -q agent tools` 通过；
- interface JSON 和构建产物 JSON 均可解析。

## 完成标准

满足以下条件后，本修复视为完成：

1. Windows x86_64/aarch64 用户无需安装 Python；
2. Windows 用户的 PATH 和 Anaconda 不影响 Agent；
3. Linux x86_64/aarch64 可使用 Python 3.12 首次创建 `.venv`；
4. 四个目标正式包在无网络条件下具备完整依赖；
5. CI 对解释器、依赖、路径和 Agent 导入进行验证；
6. macOS、Android 没有被本次修改误标记为已修复。
