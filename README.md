# safe-task-agent：先看计划，再决定要不要运行

接受任务文本，生成一组 POSIX shell 命令。默认只展示计划，**不会运行计划里的命令**。无需 API key，运行时仅依赖 Python 标准库。适合在自己控制的 Linux 环境中试验，不要将它作为不可信用户或第三方程序的隔离层。

## 两分钟上手

建议 Python 3.11、Linux 或其他具备兼容 shell 的 POSIX 系统。无需 pip 安装依赖。

```bash
python3.11 agent.py --offline-planner --task 'run: printf hello'
# JSONL 中 result 为 "dry-run"，returncode 为 null；没有运行 printf。

python3.11 agent.py --offline-planner --execute --task 'run: printf hello'
# 在交互终端逐条审阅本次全部命令，输入大写 EXECUTE 才会运行。
# 其他输入、按 Ctrl-D 或不能交互确认，均不执行。
```

0.1 版默认执行；从 0.2 起，省略参数与显式加 `--dry-run` 都只预览。
`--execute` 需要交互终端，不支持在管道里传入同意口令。
生成器每次调用可能给出不同结果；执行前显示的是**本次**将运行的完整计划，不是上次的预览。
审阅时命令展示为 JSON 字符串，控制字符和非 ASCII 字符会转义。不要批准看不懂的命令。

想确保本次任务不发送给模型服务，可加 `--offline-planner`；即使环境里已设 API key，也只用本地规则，无须修改环境。它只控制规划方式，不会限制随后获准执行的命令访问网络。

不设 `LLM_API_KEY` 默认使用离线规则。设了 key 且未加 `--offline-planner` 时，预览也会向所配置的 `LLM_BASE_URL` 发送任务以生成步骤，可能产生 API 费用。`--dry-run` 只表示不运行生成的命令，不代表离线。模型及地址选项见 `.env.example`。不要在任务、命令或日志中放密钥。

## 运行和测试

```bash
python3.11 -m unittest discover -s tests -v
python3.11 agent.py --dry-run --task 'run: printf hello' --log-file review.jsonl
make run PYTHON=python3.11 TASK='run: printf hello'
docker build -t offline-task-agent .
docker run --rm --network none offline-task-agent --task 'run: printf hello'
docker run -it --rm --network none offline-task-agent --execute --task 'run: printf hello'
```

默认记录写到 stderr；显式提供 `--log-file` 会在宿主文件系统追加 JSONL，预览模式也一样。
程序会在计划验证失败或取消执行时返回非零，执行中遇到命令失败则停止后续步骤；超时返回 124。

作为库使用时，`Agent(planner).run(task)` 也默认预览。执行需显式传入
`dry_run=False` 和受信任的 `approve(plan)` 回调；它收到本次计划的不可变元组，只有明确返回 `True` 时才运行。调用方负责让人审阅计划并做决定，不要把审批交还给生成计划的模型。

## 安全边界

运行前全计划检查以及每步执行前的命令过滤是辅助保护，不是完整的命令安全判定。实际执行使用宿主用户权限和 shell。临时工作目录、精简环境及每步超时**不隔离文件系统、网络或其他进程**。不要批准不可信的计划。容器示例关闭网络，且不应挂入敏感目录、传入密钥或授予额外特权。

## 版本来源及许可

本项目始于 2026 年 Frontier Buildathon。比赛时的最后一次提交为
[`0d20b2c`](https://github.com/baxingla888-hue/safe-task-agent/commit/0d20b2c348fe7ffcf6416c89a772c32fc4d650bc)；本版为赛后维护，不是比赛时提交的版本。

项目以 [MIT 许可证](LICENSE) 发布。
