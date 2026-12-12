# LanPulse

**给保留原厂主路由、用一台 Linux 小主机跑 Mihomo 和 Tailscale 的家庭网络。** LanPulse 可以放在单臂旁路由上，把主路由的 WAN 和客户端用量、经过 Mihomo 的流量、Tailscale 对端的连接路径放在同一个面板里。

举个例子。家里的电视直接访问互联网，笔记本经旁路由分流，出门后又用 Tailscale 连回家。只看旁路由网卡，很难知道电视用了多少流量。只看主路由，又看不出远程连接慢时是否经过中继。LanPulse 让你分别查看这几处的数据，沿着同一台设备的记录排查。

### 这些数字怎么算

- **家里总共用了多少？** 看主路由 WAN。内置采集器对接小米原厂固件，实测机型为 RD16，其他机型取决于固件接口。只读取状态和客户端信息。没有可用的网关数据时，无法推算绕过旁路主机的流量。
- **哪台设备用了多少？** 设备排行以设备和小时为单位，优先采用路由器记录，缺失时用可归属的 Mihomo 记录补位。同一设备同一小时在路由器记了 1 GiB、在 Mihomo 记了 300 MiB，综合排行计 1 GiB，代理排行单列 300 MiB。采集不完整的小时可能低估用量。
- **多少经过了 Mihomo？** 只用两侧都有有效增量的连续采样区间计算占比。Mihomo 也可能处理直连请求。接口计数包含转发、局域网通信和隧道开销，不能把各网卡、WAN 和代理用量直接相加。
- **为什么从外面连回来慢？** 从这台 Linux 主机逐个测量在线 Tailscale 对端，查看直连、中继区域、待机、离线和最近延迟。总览统计对端数量和成功样本的中位延迟。结果仅反映这台主机到各对端的路径。

### 和现有项目怎么选

| 主要需求 | 建议先看 |
| --- | --- |
| 持续发现网络资产，追踪设备变化 | [NetAlertX](https://github.com/netalertx/NetAlertX) |
| 在能看到连接跟踪表的 Linux 网关上按主机记账 | [nlbwmon](https://github.com/jow-/nlbwmon) |
| 深入分析网卡上的数据包、流和应用 | [ntopng](https://www.ntop.org/guides/ntopng/ui_guide/if_stats/interface.html) |
| 日常管理 Mihomo | [MetaCubeXD](https://github.com/MetaCubeX/metacubexd) |
| 保留现有主路由和分流策略，同时对照全家用量、设备分流和远程回家路径 | **LanPulse** |

单臂指旁路主机可以只用一个局域网接口。路由、分流、子网通告和出口节点由现有网络管理，LanPulse 不改动这些设置。服务端只用 Python 3.11+ 标准库和 SQLite WAL，前端静态资源由本机提供。原有客户端可继续使用 `GET /api/summary`。

## 安装与更新

在开发机安装 Python 3.11+、Node.js、pnpm、Ruff 或 uv，以及 ssh 和 rsync。目标主机需要 Python 3.11+、iproute2、rsync、curl 和可用的 systemd 用户服务。Mihomo、Tailscale、dnsmasq、Avahi 和兼容的小米路由器按实际环境提供数据。目标机无需安装 Node.js 或 Python 第三方包。

**访问范围**　默认监听 `0.0.0.0:9095`，没有内置账号系统。设备地址、名称和流量记录对可访问面板的人可见。请先限制到可信局域网或受控的 Tailscale 网络，或提前在目标机设置 `server.listen` 绑定指定 IPv4。不要直接暴露到公网。

```bash
pnpm --dir web install --frozen-lockfile
./deploy.sh user@host
```

部署脚本在开发机构建机型索引、检查代码、测试并构建前端，在目标机临时目录再次运行 Python 测试，通过后更新 `~/apps/mihomo-traffic-monitor/` 并重启用户服务 `mihomo-traffic-monitor.service`。首次部署安装默认配置和服务，后续保留现有配置、数据库和备注。开机启动依赖目标机的用户会话或 linger 设置。

## 本机配置

配置位于 `~/.config/lanpulse/config.toml`。也可通过服务环境变量 `LANPULSE_CONFIG` 指定文件。相对文件路径以该 TOML 的目录为基准。配置包含 HTTP 监听、数据库、统计时区、接口、网段、监控服务、数据源路径和启用的插件。保存后重启监控用户服务。[完整配置示例](config.example.toml)

已有的 `LANPULSE_TIMEZONE`、`LANPULSE_GATEWAY`、`LANPULSE_INTERFACES`、`LANPULSE_NETWORKS` 和 `LANPULSE_SERVICES` 环境变量优先。空接口、网段和服务列表使用自动检测。路由器凭据沿用独立的私有文件，配置中只指定路径。页面刷新、主题与表格布局保存在浏览器中。采样间隔和名称优先级保存在 SQLite。`sample_seconds` 只初始化新库，网页修改后实时生效。

| 数据源 | 需要准备什么 |
| --- | --- |
| 小米主路由 | `plugins.router = "xiaomi"`。在目标机的 `sources.router_credentials` 指定文件中单独设置 `RD16_PASSWORD`，可选 `RD16_HOST` 固定网关 IP。每行一个键值对，用等号分隔。文件必须由服务用户持有，权限为 `0600`。只在可信内网使用，原厂接口使用 HTTP。不需要时设为 `"disabled"`。 |
| Mihomo | `sources.mihomo_url` 指向控制接口。启用[接口认证](https://wiki.metacubex.one/en/api/)时，将密钥单独保存为权限 `0600` 的单行文件，`sources.mihomo_secret_file` 只填路径，地址使用本机回环或 HTTPS。 |
| Tailscale | 本机已加入组网，服务用户可运行 `tailscale status --json` 和 `tailscale ping`。在线对端按有限并发定时探测，也可在「链路与主机」中重测。 |
| 局域网发现 | 读取邻居表和本地租约，后台补充 Bonjour、DNS、NetBIOS 和 UPnP。跨 VLAN 或有客户端隔离时，可见范围取决于网络配置。 |

未配置路由器时，总览优先显示 Mihomo 或上联网卡，标题标明实际来源。后台的直连和代理出口检测默认请求百度首页和 Google 的 204 检测地址，代理使用本机 HTTP 端口 7890。在 `[probes]` 下可替换 HTTPS 地址、修改代理端口，或将相应地址设为空字符串关闭。浏览器只请求本机面板资源。

## 编写插件

设备发现插件与路由器采集器都在后台线程运行。它们是管理员明确启用的本地 Python 代码，以监控服务用户的权限执行。插件应为自身 I/O 设置超时。接口版本为 `API_VERSION = 1`。插件异常会留下插件名与异常类型，其他发现插件继续运行。

**设备发现**。复制示例到插件目录，在 TOML 中启用模块，再重启服务。以下例子把当前已发现的地址映射成可在设备详情中查看的名称。[可运行的插件](examples/plugins/site_labels.py)

```bash
mkdir -p ~/.config/lanpulse/plugins
cp ~/apps/mihomo-traffic-monitor/examples/plugins/site_labels.py ~/.config/lanpulse/plugins/
```

```toml
[plugins]
providers = ["discovery", "site_labels"]
plugin_directory = "plugins"

[plugins.options.site_labels.names]
"192.0.2.12" = "Studio display"
```

将示例地址替换为实际设备地址。模块声明 `SOURCE` 并实现 `collect(devices, stopped, options)`。`devices` 提供只读的 IP/MAC 记录，`stopped` 是退出事件。返回或逐项产出含 `ip`、`kind`、`value` 的记录，`kind` 可为 `name`、`model` 或 `service`。服务按现有地址归并，每轮每插件最多读取 4096 条。名称沿用现有编辑、优先级及来源标记。查看 `GET /api/devices` 的 `scan.providers` 可获得最近一次执行结果。内置模块 `discovery` 提供 Bonjour、PTR、NetBIOS 与 UPnP。

**路由器采集**。将 `plugins.router` 设为 `xiaomi`、`disabled` 或本地模块名。外部模块实现 `open_router(options)`，返回带有 `poll()` 方法的实例。每次成功采集返回以下结构，缺失的速率或计数可省略。速率单位是 B/s，累计计数单位是字节。服务使用采集时刻和单调时钟积分，并将结果接入现有 WAN 图和设备历史。

```python
{
    "name": "Home gateway",
    "wan": {"up": 30, "down": 200, "upload_bytes": 12000, "download_bytes": 65000},
    "devices": [{"ip": "192.0.2.12", "mac": "02:00:00:00:00:12", "name": "Studio", "up": 10, "down": 120}],
}
```

## 设备识别数据

Apple 机型取自 [blacktop/ipsw](https://github.com/blacktop/ipsw/tree/c919d427621f4bfc79773a29c951c17625f10dc6/pkg/info/data)，Android 机型来自 [bsthen/device-models](https://github.com/bsthen/device-models/tree/2487ee3339614b595faf1839eca71c34dcdb45a1) 整理的 Google Play 设备列表。部署时在开发机按[版本清单](catalog/sources.json)获取并校验数据和许可证，生成只读 SQLite 索引。目标机只做本地查询，设备名称、IP 和 MAC 无需提交给第三方。型号不明确时保留原始记录。

可用 `python3 -m tools.build_catalog --ensure` 预构建索引。离线构建时，把对应提交的仓库放到同一目录的 `blacktop/ipsw` 和 `bsthen/device-models` 下，执行 `python3 -m tools.build_catalog --from-dir <目录>`。更新来源时一起更新提交号、两个 SHA-256 和许可说明。

**网卡厂商**独立使用 IEEE 注册表，依次匹配 36、28、24 位前缀。本地管理地址不推断 OUI。登记厂商可能是网卡供应商，不能仅凭它判断手机型号。源码不附带生成的数据库。可在开发机构建 `oui.sqlite3` 后随部署同步，或在目标机用 `sources.oui_database` 指向自建库。

更新前缀库时，可从 IEEE Registration Authority 下载 MA-L、MA-M、MA-S 和 IAB 的 CSV，使用下列命令导入。工具先构建临时库，成功后再替换目标文件。已运行的服务需重启以更新查询缓存。[MA-L](https://standards-oui.ieee.org/oui/oui.csv) · [MA-M](https://standards-oui.ieee.org/oui28/mam.csv) · [MA-S](https://standards-oui.ieee.org/oui36/oui36.csv) · [IAB](https://standards-oui.ieee.org/iab/iab.csv)

```bash
python3 tools/import_oui.py oui.sqlite3 oui.csv mam.csv oui36.csv iab.csv
```

## 开发检查

`./check.sh` 运行 Ruff lint 与格式检查、Python 测试、Biome 检查、TypeScript 类型检查和 Vite 构建。自动排版可使用 `uvx ruff==0.17.6 format .` 和 `pnpm --dir web format`。前端依赖仅用于开发和构建。

## 显示名称

填写备注名后，各页面直接显示备注名。清空备注会恢复该设备已选定的来源或自动命名。自动模式通过厂商、系统、设备型号和主机名中的产品标识识别 Apple 设备，包括使用私有 MAC 的设备。Apple 设备依次尝试 Bonjour 友好名和 .local 主机名，缺少有效名称时回到全局顺序。第三方设备广播 AirPlay 服务仍沿用自己的命名规则。

## 浏览界面

点击固定顶栏的页名可切换页面，上一级链接返回总览。侧栏底部显示采样状态和页面上次成功刷新的本地时间。悬停可查看刷新间隔、采样间隔和最近一次采样时间。点击旁边的齿轮进入设置，分别选择浏览器刷新频率、服务端采样频率和三态主题。

设备名左侧的图标表示设备类型，右侧的小图标表示系统或手机品牌。识别优先使用本机和 Tailscale 上报的系统，其次参考型号、主机名和手机厂商。局域网主机名与唯一对端名相同时，可借用对端的系统提示，两端的流量和地址仍各自归属原设备。识别信息不足时省略右侧图标。悬停图标或打开设备详情可查看文字说明。可在设备清单中按平台或品牌搜索。

在设备详情顶部点名称、图标或第二行备注即可编辑。点地址复制，点「最近动态」筛选事件。服务端口来自 DNS-SD 的 SRV 记录、UPnP 通告的描述地址或插件报告。窄屏默认展示卡片，筛选条件可在工具栏展开。表头右边缘支持拖动改宽，双击或按 Enter 适配内容，左右键微调，Home 恢复默认。列宽随布局保存在浏览器中。

## 开源许可

LanPulse 自有代码采用 [MIT](LICENSE)。第三方依赖、图标和设备数据各自适用原始许可，见[第三方说明](THIRD_PARTY.md)。提交问题时请使用匿名示例，移除真实设备名称、地址、配置、数据库和导出记录。
