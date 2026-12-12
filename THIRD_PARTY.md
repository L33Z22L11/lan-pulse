# 第三方数据和组件

[MIT 许可](LICENSE)覆盖 LanPulse 自有代码。生成的机型索引、IEEE 注册表数据和前端依赖分别保留其来源和许可。源码包不含下载的数据、私有配置或构建产物。

## 机型和网卡厂商

| 用途 | 数据来源 | 处理方式 |
| --- | --- | --- |
| Apple 硬件标识和机型名 | [blacktop/ipsw 数据目录](https://github.com/blacktop/ipsw/tree/c919d427621f4bfc79773a29c951c17625f10dc6/pkg/info/data) · [MIT](https://github.com/blacktop/ipsw/blob/c919d427621f4bfc79773a29c951c17625f10dc6/LICENSE) | 提取型号、名称、产品系列和系统，区分 iOS 与 iPadOS |
| Android 型号和品牌 | [bsthen/device-models](https://github.com/bsthen/device-models/tree/2487ee3339614b595faf1839eca71c34dcdb45a1) · [Apache-2.0](https://github.com/bsthen/device-models/blob/2487ee3339614b595faf1839eca71c34dcdb45a1/LICENSE) | 上游源自 Google Play 支持设备列表。提取产品代码、品牌和商品名 |
| MAC 前缀登记机构 | [IEEE Registration Authority](https://standards.ieee.org/products-programs/regauth/) | 用户自行取得 CSV，在本地导入。登记机构和产品品牌分开保存 |

[构建脚本](tools/build_catalog.py)按[清单](catalog/sources.json)锁定提交，验证数据和许可文本的 SHA-256，规范化别名，剔除歧义键。生成的 SQLite 文件在 `sources` 表保留每个仓库的提交号、许可名和完整许可文本。重新分发生成数据前，请核对相应数据源的许可和使用条件。

## 浏览器组件

前端依赖版本由 [pnpm 锁文件](web/pnpm-lock.yaml)固定。构建时 Vite 生成 `web/dist/THIRD_PARTY_NOTICES.md`，随静态文件一起部署。

- [Lucide](https://github.com/lucide-icons/lucide/blob/main/LICENSE) 提供设备和操作图标，适用 ISC 许可，源自 Feather 的部分适用 MIT。
- [React Icons](https://github.com/react-icons/react-icons) 提供图标组件。此项目使用其中的 [Remix Icon 4.2.0](https://github.com/Remix-Design/RemixIcon/tree/v4.2.0) 和 [Simple Icons 12.14.0](https://github.com/simple-icons/simple-icons/tree/12.14.0)，对应 Apache-2.0 和 CC0-1.0。
- 产品名称和标志用于识别相应设备与系统，相关商标归各自所有者。
