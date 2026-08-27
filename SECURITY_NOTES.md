# Security Notes — Import Parser v0.2.4

## 核心信任边界

原始通知只能存在于 tkinter 文本框和当前进程内存。`intake.py` 在构造任何模型
请求前完成四类本地引用处理：

```text
秘密值   -> SECRET_REF_n
用户名   -> USERNAME_REF_n
HTTP(S)  -> URL_REF_n（仅本地保存原值）
线路候选 -> ROUTE_REF_n（模型只见引用和已验证标签）
```

四种引用表禁止序列化，`repr` 只显示计数；成功、取消、关闭、失败或新一轮解析时
销毁。未标注的高熵疑似凭据会在模型调用前失败关闭。

用户名/秘密标签只来自本地固定 allowlist。扫描器允许标签出现在行内，值在下一个
已知用户名/秘密标签、URL 或行尾处停止；不会把后续密码字段吞进用户名。线路标签
从 URL 同行前缀或最近的非空描述行确定性提取，常见名称本地归一化，无有效名称时
按源顺序生成 `线路1`、`线路2`。凭据内容不会参与线路标签括号清理。

字段值起始位置的标签形文本属于当前值，不会再次成为字段边界；因此 `user`、
`username123`、`password123`、`tokenABC123` 等值会完整进入本地引用。只有更后面的
独立 allowlist 标签才可终止当前字段，避免原始前缀或截断凭据留在模型可见文本中。

安全密码等已识别秘密行只对四种明确的一次性展示后缀做窄拆分：`（仅发送一次）`、
`(仅发送一次)`、`（仅显示一次）`、`(仅显示一次)`。后缀作为非秘密语义留在净化
文本中，凭据引用只映射到后缀前的值；其他任意括号内容不会被通用剥离。

模型只能返回严格 schema。根对象和线路对象均为 `additionalProperties: false`；
所有引用、动态线路候选和既有 `service_id` 在本地再次验证。模型 schema 不包含
线路标签或 URL 字段，因此不能发明线路标签。普通标量必须来自本地服务名候选、
净化文本或本地登记，降低模型凭空编造值的风险。

split-endpoint 只由本地固定 allowlist 识别。单个无歧义组件块至少包含 protocol 与
host，port 可选；协议、端口、主机和 IPv6 方括号均在本地确定，合成 URL 复用现有
生产 URL policy。组件行随后被本地 route 引用替换，原始 host/IP 和合成 URL 不进入
模型载荷。重复组件、跨无关行/字面 URL 配对、无效/不完整组件，以及 host 在其他
净化字段、服务候选或线路标签中的泄漏可能性都失败关闭。模型 schema、prompt 和
标量 grounding 未放宽，模型不能拼接 protocol/host/port 或输出 URL/线路标签。

裸首行服务名只是现有强候选之后的 fallback，限制为 1–40 字符并拒绝已知字段、
URL/ref、控制字符和固定通用成功/通知文本。

## OpenAI 边界

- 官方 SDK 和 Responses API；
- 默认模型精确为 `gpt-5.6-sol`；
- Structured Outputs 严格 JSON Schema；
- `store=False`；
- 单轮请求；无 tools、Web、MCP、conversation、background；
- 模型可见服务登记不含 item ID；
- SDK、JSON 或验证异常统一转换成不含请求/响应内容的固定错误。

`OPENAI_API_KEY` 只从环境读取。项目没有密钥设置页面、密钥数据库或配置文件。

## URL 边界

本地策略拒绝 userinfo、敏感查询参数名、fragment、CR/LF、控制字符、畸形主机和
无效端口。生产线路可用 HTTPS；HTTP 不改写，但写入前必须在独立风险对话框中选择
Yes。选择 No 不执行写入；选择 Yes 后该风险框本身作为最终确认，不再追加通用确认。
scheme、hostname、domain hint、原始 IP 和显式端口等底层分析只在
本地策略内部使用，不在用户预览中逐项显示；需要人工关注的结论转换为自然语言风险
提示。内部 domain hint 只取最后两个标签，不是 Public Suffix List 结论。

## 1Password 边界

生产保险库常量为 `Emby`。命令不接受用户或模型提供的保险库，不执行 vault/item
list、move 或 share。唯一的 item delete 形式固定为既有服务成功切换后的
`op item delete OLD --vault Emby --archive`；必须带 `--archive`，不允许永久删除。

新建路径：

- 只在确认后生成服务 UUID；
- Login JSON 只在内存构造；
- 自定义 section 先在顶层 `sections` 中用唯一稳定 ID 声明，字段只引用 section ID；
- 凭据只进入 `op item create ... -` 的 stdin；
- argv 数组、`shell=False`、无明文临时文件；
- 子进程文本 I/O 显式固定为严格 UTF-8，不依赖 Windows 当前区域编码；
- raw stdout/stderr 被捕获但从不打印、记录或附加到异常；
- 只保留创建结果中的 item ID 和标题；
- 字段级核对线路、订阅和 `Identity.service_id`；
- 验证完成后才原子保存本地登记。

既有服务重建路径：

- 只在本地登记匹配且用户明确确认“重建并替换”后执行；
- 当前通知必须提供用户名、密码和至少一条本地选择线路，缺一即在任何 `op` 调用前
  返回 `RESULT=RECREATE_INPUT_INCOMPLETE`；
- `prepare()` 不读取旧项目字段，不从旧项目补齐账号、密码或线路；
- 新项目沿用登记中的 service ID，只包含当前通知的本地引用；
- 动态标签继续拒绝反斜杠及其 NFKC 全角等价形式，并保留账号、凭据、身份、订阅和
  `notesPlain` 标签；
- 固定顺序为创建新项目、回读新项目、原子切换 registry、最后归档旧项目；
- registry 切换保留原 service ID、显示名和别名，并对预期旧 item ID 做比较检查；
- 底层原地更新函数保留作兼容，但生产工作流不调用。

所有写入在调用前消耗一次性会话。超时、非零退出、输出结构异常或回读不匹配均
不自动重试。新项目创建失败或不确定时，registry 和旧项目不变。创建成功但回读
失败时，新项目可能存在，registry 仍指向旧项目且旧项目不归档。回读成功但 registry
切换失败返回 `RECREATE_PARTIAL_NEW_CREATED_REGISTRY_NOT_SWITCHED`，新项目保留且旧
项目不归档。切换成功但归档失败返回 `RECREATE_PARTIAL_OLD_NOT_ARCHIVED`，registry
继续指向新项目，并要求用户手工归档旧项目。所有情形均禁止自动重试或补偿性删除。

唯一例外是 Archive 命令的 stderr 严格证明“精确旧 item ID 不是精确 `Emby` vault
中的项目”：分类器只接受一个非空行、固定 `[ERROR]`、CLI 时间戳、精确 ID、精确
vault 和完整 `isn't an item` 句式。可选尾句也必须精确为 CLI 的 UUID/name/domain
提示。仅此签名返回正常成功及 `OLD_ITEM_ALREADY_ABSENT=YES`。`any vault`、错误 ID、
错误 vault、额外错误行、stdout-only 文本、认证、权限、超时及未知输出一律失败关闭。
原始 stderr 只在当前函数内用于布尔分类，随后丢弃，不进入异常、UI 或审计。

## 本地登记和审计

`services.json` 只含服务 UUID、显示名、别名和 item ID；传给模型的公开视图删除
item ID。归一化别名跨记录重复会拒绝加载或新建；模型称为新服务但别名已有匹配时
停止，避免静默重复建项。重建不会预读旧项目的 `Identity.service_id`；本地登记是
逻辑服务身份来源，新项目回读必须精确匹配该 service ID 后才允许切换登记。

`audit.jsonl` 是字段白名单，不是事后脱敏器。每行恰好包含：

```json
{
  "timestamp": "...",
  "request_id": "...",
  "service_id": "...",
  "operation": "create|recreate_existing",
  "changed_field_roles": ["routes", "expires"],
  "result": "PASS|FAIL"
}
```

禁止加入原文、URL、URL 哈希、用户名、凭据、服务器名、item ID、item JSON、模型
原始响应、CLI stdout/stderr 或 API key。

## 威胁模型限制

- 同一 Windows 用户下的恶意进程可能观察非秘密更新 argv 或进程内存；v0.2 不
  试图抵御已完全控制本机用户会话的攻击者。
- Python 字符串无法保证物理内存的可验证擦除；`clear()` 是生命周期和可达性控制，
  不是取证级内存清除。
- 应用不联网探测 Emby 线路，也不验证线路归属、TLS 证书或可达性。
- 本地登记没有多进程锁。首次 MVP 应单实例使用；并发写入不在 v0.2 范围内。
- 当前成果只通过离线测试；真实 CLI 版本、桌面集成和生产保险库行为仍需独立审查
  后由用户首次验收。

历史 P1 dummy 模块和手工探针保留用于审计回溯，不授予再次运行 dummy 探针或
访问生产数据的权限。
