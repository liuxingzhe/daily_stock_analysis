# 本地模型每日分析 / Daily analysis on the runner

若钉钉机器人启用了自定义关键词，请把其中一个准确关键词存为 Actions Secret `DINGTALK_WEBHOOK_KEYWORD`。每段标题和正文都会带上该词。遇到拒收时会停止发送后续分段，仅显示原因类别。部分个股未通过校验时，报告会提示缺项，只列出有效摘要。全部无效时不发送。

在 GitHub 仓库中打开 **Settings → Secrets and variables → Actions**。将 `STOCK_LIST`、`DINGTALK_WEBHOOK_URL`、`DINGTALK_SECRET` 存到 Secrets，在 Variables 中将 `LLM_OLLAMA_MODELS` 设为单个本地模型标签，例如 `qwen3:4b-instruct-2507-q4_K_M`。可选变量 `ANALYSIS_TIMEOUT_MINUTES` 默认 60。不要将自选股或机器人地址写进仓库文件。

在 Actions 启用「每日股票分析 · 本地模型」并保持原版「每日股票分析」停用。非空的模型变量也会跳过旧工作流。点击 Run workflow 并勾选试运行时，仅分析第一只股票并向已配置的钉钉群发送一份标有试运行的报告。常规任务于周一到周五北京时间 08:30、11:30、15:30 排队，使用交易日过滤和完整的自选列表，行情源和排队情况可能造成延迟。全部休市时跳过。

执行器按次启动 CPU 版 Ollama，只监听回环地址，不注入云端模型密钥，也没有付费模型回退。模型运行结束后销毁。分析沿用 `main.py --no-notify`，禁用公共搜索、筹码和基本面聚合，减轻免费接口和 CPU 的负担。仅将生成的报告发送给签名钉钉机器人，不上传原始日志和报告。仓库公开时执行状态仍然公开。若无新鲜的有效个股报告，任务不会发送；部分失败时只发送成功的标的。接口响应成功不代表群成员已阅读。

在 Actions 页面可停用新工作流。恢复旧版前应先核对旧版 API 计费、公开日志及报告上传策略，移除该模型变量后再手动启用旧版。公开仓库长期没有活动时，GitHub 可能停用定时任务，请留意通知。

### CPU 耗时控制

此工作流启用可选的 `LOCAL_CPU_BRIEF=true`，将中文个股分析输入限制为行情和趋势快照，输出限制为 512 个 token。群消息展示技术摘要、量价与风险，省略完整模板的默认操作建议。该选项默认关闭，仅适用于本机回环地址。公开日志只显示固定的进度标签。

## English

If the DingTalk bot requires a custom keyword, set one exact keyword in the `DINGTALK_WEBHOOK_KEYWORD` Actions secret. It appears in every chunk's title and body. The sender stops on rejection and only logs a fixed error category. An incomplete report includes a warning and validated summaries only. No report is sent if every result fails validation.

Set the repository secrets `STOCK_LIST`, `DINGTALK_WEBHOOK_URL` and `DINGTALK_SECRET`. Set the Actions variable `LLM_OLLAMA_MODELS` to one local Ollama tag (see above). The optional `ANALYSIS_TIMEOUT_MINUTES` defaults to 60. Enable `01-daily-local.yml` and leave the original workflow disabled. A non-empty model variable also gates the original job.

The weekday schedule queues at 00:30, 03:30 and 07:30 UTC and applies the existing trading calendar. Manual sample mode forces just the first watchlist entry and sends a labeled test to DingTalk. The CPU model is local to the ephemeral runner, with no paid API fallback. Public search, chip distribution and fundamental aggregation are disabled. Only validated stock reports are forwarded, with any available market review, without publishing raw logs or reports. Partial failures can omit symbols. Disable the local workflow to stop. Before re-enabling the original workflow, review possible costs and public artifacts, then remove the model variable.

The workflow enables `LOCAL_CPU_BRIEF=true` (off by default). Chinese stock analysis over loopback uses a compact price and trend snapshot and a 512-token response budget. The message shows a technical summary and risks without template-generated trading labels.
