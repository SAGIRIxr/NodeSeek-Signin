## 所有内容均Fork自[yowiv/NodeSeek-Signin](https://github.com/yowiv/NodeSeek-Signin)
# NodeSeek-Signin

<div align="center">
  
![NodeSeek](https://img.shields.io/badge/NodeSeek-自动签到-green)
![Python](https://img.shields.io/badge/Language-Python-blue)

</div>

## 📝 项目介绍

这是一个用于 NodeSeek 论坛自动签到的工具，支持通过 GitHub Actions、青龙面板或 Docker 定时自动签到，帮助用户轻松获取论坛每日"鸡腿"奖励。

同源的 MoviePilot 插件版本见 [SAGIRIxr/MoviePilot-Plugins](https://github.com/SAGIRIxr/MoviePilot-Plugins/tree/main/plugins.v2/nodeseeksignin)。

## 🆕 本次更新（重要）

NodeSeek 现在同时上了 Cloudflare 挑战和登录接口签名，老版本的两个做法都已失效：

- **移除了 TLS 指纹轮换**。之前被 403 时会挨个换 `impersonate`（chrome99 → safari260 …）重试，这是**完全无效**的操作：curl 不会执行 JS，Cloudflare 的挑战是 JS 挑战，换多少个 TLS 指纹都过不去，只是把一次失败放大成三十次失败、白白拖长运行时间。现在固定一个新版 Chrome 指纹，真正的通行证由浏览器取回的 `cf_clearance` 提供。
- **账密登录改为浏览器仿真**。NodeSeek 的 `/api/account/signIn` 除了验证码令牌，还要前端 `preLogin` 模块按浏览器指纹算出的 `x-integrity-token`，纯 HTTP 请求造不出来。现在登录、签到、收益统计全部在真实浏览器（[CloakBrowser](https://github.com/CloakHQ/cloakbrowser)）里跑完，再把拿到的会话 Cookie 回写。

配套改动：

- 被 Cloudflare 挑战时才启动浏览器取 `cf_clearance`（缓存 6 小时复用），只用有效 Cookie 签到的用户全程不碰浏览器，开销和以前一样。
- 新增 `cf-mitigated` 响应头识别，能准确区分"Cookie 失效"和"被 Cloudflare 拦截"。
- 多账号汇总成一条通知，不再一个账号刷一条。
- 新增随机延迟、多账号随机间隔、代理、收益统计周期等配置项。
- 2Captcha 与 YesCaptcha 协议一致，合并为同一个解决器（`twocaptcha.py` 已删除，配置方式不变）。

> ⚠️ **首次务必填入一份有效 Cookie**：NodeSeek 对机房 IP 有风控，没有可信会话历史时，账密登录会被要求邮箱验证码而失败。请先在浏览器登录 nodeseek.com，复制整段 Cookie 填入 `NS_COOKIE`；之后 Cookie 失效时账密登录刷新才能绕开邮箱验证。GitHub Actions 用的是机房 IP，尤其需要注意这一点，必要时配置 `NS_PROXY` 走干净 IP。

## ✨ 功能特点

- 📅 支持 GitHub Actions 自动运行
- 🦉 支持青龙面板定时任务
- 🐳 支持 Docker（Cookie 存文件）
- 🍪 支持 Cookie 或账号密码登录方式
- 👥 支持多账号批量签到
- 🛡️ 被 Cloudflare 挑战时自动用真实浏览器取通行证
- 🔐 支持多种验证码解决方案
  - YesCaptcha 商业服务（付费/赠送）
  - 2Captcha 商业服务（付费）
  - 自建 CloudFreed 服务（免费）
- 📱 支持多种通知推送渠道(需在blank.yml添加对应变量)
- 🔄 自动更新Cookie并保存至GitHub变量/青龙变量/文件

## 📦 依赖

```bash
pip install -r requirements.txt
```

| 依赖 | 必要性 | 说明 |
| :--: | :----: | :--- |
| `curl_cffi` | 必需 | 带浏览器 TLS 指纹的 HTTP 客户端 |
| `requests` | 必需 | GitHub 变量写入、CloudFreed 解决器 |
| `cloakbrowser` | 建议 | 真实浏览器内核，账密登录与过 Cloudflare 挑战必需；首次运行会下载约 200MB 内核 |

只用现成 Cookie 签到、且 IP 没被 Cloudflare 挑战时，可以不装 `cloakbrowser`，脚本会自动降级成纯 HTTP 请求；设 `NS_BROWSER=0` 可强制禁用浏览器流程。

## 🚀 使用方法

### 方式一：GitHub Actions

1. Fork 本仓库到自己的 GitHub 账号下
2. 在仓库的 `Settings > Secrets and variables > Actions` 中添加以下必要配置：

| 变量名称 | 必要性 | 说明 |
| :------: | :----: | :--- |
| `NS_COOKIE` | **建议** | NodeSeek 论坛的用户 Cookie，可在浏览器开发者工具(F12)的网络请求中获取，多账号用`&`或换行符分隔 |
| `NS_USER`/`NS_USER1` | 可选 | NodeSeek 论坛用户名，当 Cookie 失效时使用 |
| `NS_PASS`/`NS_PASS1` | 可选 | NodeSeek 论坛密码 |
| `TG_BOT_TOKEN` | 可选 | Telegram 机器人的 Token，用于通知签到结果 |
| `TG_USER_ID` | 可选 | Telegram 用户 ID，用于接收通知 |
| `TG_THREAD_ID` | 可选 | Telegram 超级群组话题 ID，用于在特定话题中发送通知 |
| `GH_PAT` | 可选 | GitHub Personal Access Token，用于自动更新Cookie变量 |

> **注意**：若仅设置 Cookie 但未配置验证码服务，当 Cookie 过期后无法自动登录获取新 Cookie。

工作流默认会下载并缓存浏览器内核；如果你只用 Cookie 签到，可在 `Settings > Secrets and variables > Actions > Variables` 添加仓库变量 `NS_BROWSER=0` 跳过这一步，运行更快。

### 方式二：青龙面板

在青龙面板中执行以下命令克隆本仓库：

```bash
ql repo https://github.com/SAGIRIxr/NodeSeek-Signin.git
```

如需账密登录能力，在青龙依赖管理中安装 Python 依赖 `cloakbrowser`，或在容器内执行：

```bash
pip install cloakbrowser && python -m cloakbrowser install
```

然后在环境变量中添加所需配置。

### 方式三：账号密码登录（自动获取新Cookie）

当 Cookie 失效时，脚本会启动真实浏览器，用账号密码登录、签到并把新的会话 Cookie 回写到 GitHub 变量 / 青龙变量 / 文件。登录需要通过 Turnstile 验证码验证，支持以下三种验证码解决方案：

#### 方案A：YesCaptcha 商业服务（推荐）

1. 访问 [YesCaptcha](https://yescaptcha.com/i/k2Hy3Q) 注册账号
2. 注册后联系客服可免费获得余额（约可使用60次登录）
3. 配置以下环境变量：

| 变量名称 | 说明 |
| :------: | :--- |
| `CLIENTT_KEY` | YesCaptcha 的 API 密钥 |
| `NS_USER1`/`NS_USER2`... | NodeSeek 论坛用户名 |
| `NS_PASS1`/`NS_PASS2`... | NodeSeek 论坛密码 |
| `SOLVER_TYPE` | 设置为 `yescaptcha` |

> **提示**：YesCaptcha 提供两个服务节点，可通过 `API_BASE_URL` 指定：
> - 国际节点：`https://api.yescaptcha.com`（默认）
> - 国内节点：`https://cn.yescaptcha.com`

#### 方案B：2Captcha 商业服务

1. 访问 [2Captcha](https://2captcha.com/) 注册账号并充值
2. 在控制台获取 API 密钥
3. 配置以下环境变量：

| 变量名称 | 说明 |
| :------: | :--- |
| `CLIENTT_KEY` | 2Captcha 的 API 密钥 |
| `NS_USER1`/`NS_USER2`... | NodeSeek 论坛用户名 |
| `NS_PASS1`/`NS_PASS2`... | NodeSeek 论坛密码 |
| `SOLVER_TYPE` | 设置为 `2captcha` |

#### 方案C：CloudFreed 自建服务（免费，需自行部署）

```bash
docker run -itd   --name cloudflyer   -p 3000:3000   --restart unless-stopped   jackzzs/cloudflyer -K 你的客户端密钥 -H 0.0.0.0
```

配置以下环境变量：

| 变量名称 | 说明 |
| :------: | :--- |
| `API_BASE_URL` | CloudFreed 服务地址，如 `http://192.168.1.100:3000` |
| `CLIENTT_KEY` | CloudFreed 服务的客户端密钥 |
| `NS_USER1`/`NS_USER2`... | NodeSeek 论坛用户名 |
| `NS_PASS1`/`NS_PASS2`... | NodeSeek 论坛密码 |
| `SOLVER_TYPE` | 设置为 `turnstile`（默认值） |

### 多账号配置方法

本脚本支持多账号签到，配置方法如下：

#### 1. Cookie方式

使用 `NS_COOKIE` 环境变量设置多账号，账号之间使用 `&` 或换行符分隔：

```
# 使用 & 分隔多个Cookie
NS_COOKIE=Cookie1&Cookie2&Cookie3

# 或使用换行符分隔
NS_COOKIE=Cookie1
Cookie2
Cookie3
```

#### 2. 用户名密码方式

使用编号变量设置多账号：

```
# 第一个账号
NS_USER1=用户名1
NS_PASS1=密码1

# 第二个账号
NS_USER2=用户名2
NS_PASS2=密码2

# 第三个账号
NS_USER3=用户名3
NS_PASS3=密码3

# 依此类推...
```

> **注意**：基本的 `NS_USER` 和 `NS_PASS` 变量也会被识别，系统会自动检测所有设置的账号，并依次执行签到操作。变量名必须带 `NS_` 前缀（不带前缀的 `USER` 在 Linux/青龙环境下会与系统变量冲突，已不再支持）。账密的顺序需与 Cookie 一一对应。

## 🔑 GitHub Personal Access Token 设置

为了实现自动更新Cookie功能，脚本需要使用GitHub Personal Access Token (PAT)将获取的新Cookie保存到仓库变量中。

### 1. 创建Personal Access Token

1. 登录您的GitHub账户
2. 点击右上角头像 → 选择 "Settings"（设置）
3. 滚动到页面底部 → 点击 "Developer settings"（开发者设置）
4. 在左侧菜单选择 "Personal access tokens" → 点击 "Tokens (classic)"
5. 点击 "Generate new token" → 选择 "Generate new token (classic)"
6. 配置token：
   - 名称：填写一个描述性名称，如 "NodeSeek签到脚本"
   - 过期时间：根据需要选择（推荐90天或更长）
   - 勾选权限：
     - `repo` (完整的仓库访问权限)
     - `workflow` (用于管理GitHub Actions)
7. 点击页面底部的 "Generate token" 按钮
8. **立即复制生成的token**，关闭页面后将无法再次查看

### 2. 添加到仓库Secrets

1. 进入您的NodeSeek-Signin仓库
2. 点击 "Settings" → "Secrets and variables" → "Actions"
3. 点击 "New repository secret"
4. 名称填写：`GH_PAT`
5. 值填写：刚才复制的Personal Access Token
6. 点击 "Add secret" 保存

完成以上设置后，签到脚本可以自动将有效的Cookie保存到GitHub仓库变量中，下次运行时直接使用，减少重复登录和验证码操作。

## 🔧 环境变量完整说明

| 变量名称 | 必要性 | 默认值 | 说明 |
| :------: | :----: | :----: | :--- |
| `NS_COOKIE` | 建议 | - | NodeSeek 论坛的用户 Cookie，多账号使用`&`或换行符分隔 |
| `NS_USER1`、`NS_USER2`... | 可选 | - | NodeSeek 论坛用户名，当 Cookie 失效时使用 |
| `NS_PASS1`、`NS_PASS2`... | 可选 | - | NodeSeek 论坛密码 |
| `NS_RANDOM` | 可选 | true | 随机鸡腿奖励（true=随机1~11个，false=固定5个） |
| `NS_STATS_DAYS` | 可选 | 30 | 收益统计周期（天） |
| `NS_RANDOM_DELAY` | 可选 | 0 | 开跑前随机延迟 0~N 分钟，避免每天固定时刻请求，0 为关闭 |
| `NS_ACCOUNT_DELAY` | 可选 | 0 | 多账号之间随机等待 1~N 秒，0 为关闭 |
| `NS_PROXY` | 可选 | - | 代理地址，如 `http://user:pass@host:port`，签到/验证码/浏览器都会走 |
| `NS_BROWSER` | 可选 | 1 | 设为 `0` 禁用浏览器流程（不再取 cf_clearance，也不能账密登录） |
| `NS_IMPERSONATE` | 可选 | chrome131 | curl_cffi 的 TLS 指纹版本，一般无需修改 |
| `SOLVER_TYPE` | 可选 | turnstile | 验证码解决方案（turnstile/yescaptcha/2captcha） |
| `API_BASE_URL` | 条件必需 | - | 验证码服务地址；`turnstile` 必填（CloudFreed 地址），其它留空用官方节点 |
| `CLIENTT_KEY` | 条件必需 | - | 验证码服务客户端密钥，账密登录时必需 |
| `GH_PAT` | 可选 | - | GitHub Personal Access Token，用于自动更新Cookie变量 |
| 各类通知变量 | 可选 | - | 支持多种推送通知平台配置 |

## 📊 验证码服务对比

| 服务 | 类型 | 优点 | 缺点 | 推荐指数 |
| :--: | :--: | :--- | :--- | :------: |
| YesCaptcha | 商业服务 | 稳定可靠、易于配置 | 付费服务（有免费额度） | ★★★★★ |
| 2Captcha | 商业服务 | 老牌平台、稳定可靠 | 付费服务 | ★★★★☆ |
| CloudFreed | 自建服务 | 免费、无次数限制 | 需要自行部署维护 | ★★★☆☆ |

## ❓ 常见问题

**签到返回「Cookie 已失效（请求被 Cloudflare 挑战）」**
说明 NodeSeek 的 WAF 对这条 session 下发了挑战，通常就是 Cookie 真的过期了。配好账密和验证码服务会自动重新登录；没配的话请手动更新 `NS_COOKIE`。

**账密登录提示「登录被风控拦截：NodeSeek 要求邮箱验证码」**
当前出口 IP 没有可信会话历史（机房 IP 常见）。先用浏览器登录一次拿到 Cookie 填进 `NS_COOKIE`，或用 `NS_PROXY` 换一个干净 IP。

**提示「未安装 CloakBrowser 浏览器仿真环境」**
执行 `pip install cloakbrowser`。只用 Cookie 签到可以忽略这条提示，或设 `NS_BROWSER=0` 关掉。

## ⚠️ 免责声明

本项目仅供学习交流使用，请遵守 NodeSeek 论坛的相关规定和条款。
