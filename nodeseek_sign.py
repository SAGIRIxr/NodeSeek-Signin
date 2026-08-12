# -*- coding: utf-8 -*-

import json
import os
import random
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Optional, Tuple

from curl_cffi import requests

from yescaptcha import YesCaptchaSolver, YesCaptchaSolverError
from turnstile_solver import TurnstileSolver, TurnstileSolverError

# ---------------- NodeSeek 站点常量 ----------------
SIGNIN_PAGE = "https://www.nodeseek.com/signIn.html"
SIGNIN_API = "https://www.nodeseek.com/api/account/signIn"
ATTENDANCE_API = "https://www.nodeseek.com/api/attendance"
CREDIT_API = "https://www.nodeseek.com/api/account/credit/page-"
SITEKEY = "0x4AAAAAAAaNy7leGjewpVyR"


def _get_env_str(name: str, default: str = "") -> str:
    """读取环境变量并去掉空白；若为空字符串则回退 default。"""
    v = os.getenv(name)
    if v is None:
        return default
    v = str(v).strip()
    return v if v else default


def _get_env_bool(name: str, default: bool = False) -> bool:
    v = _get_env_str(name, "").lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on", "y")


def _get_env_int(name: str, default: int = 0) -> int:
    try:
        return int(float(_get_env_str(name, str(default))))
    except (TypeError, ValueError):
        return default


# curl_cffi 的 TLS 指纹只能骗过纯 TLS 层的校验，Cloudflare 的 JS 挑战它一个都过不了，
# 所以这里不再轮换指纹（换一百个也是 403），固定一个新版 Chrome 即可，
# 真正的通行证由下面的浏览器流程取回的 cf_clearance 提供。
IMPERSONATE_VERSION = _get_env_str("NS_IMPERSONATE", "chrome131")

# 允许通过 NS_PROXY 走代理（NodeSeek 对机房 IP 有风控，家宽/干净代理成功率更高）
NS_PROXY = _get_env_str("NS_PROXY", "")
PROXIES = {"http": NS_PROXY, "https": NS_PROXY} if NS_PROXY else None

# 是否允许启动浏览器（取 Cloudflare 通行证 / 账密登录都依赖它），设 0 可完全禁用
BROWSER_ENABLED = _get_env_bool("NS_BROWSER", True)

# cf_clearance 有效期通常较长，这里保守按 6 小时复用
CF_CACHE_TTL = 6 * 3600

# ---------------- 通知模块动态加载 ----------------
hadsend = False
send = None
try:
    from notify import send
    hadsend = True
except ImportError:
    print("未加载通知模块，跳过通知功能")

# ---------------- 环境检测函数 ----------------
def detect_environment():
    """检测当前运行环境"""
    # 优先检测是否在 Docker 环境中
    if os.environ.get("IN_DOCKER") == "true":
        return "docker"

    # 检测是否在青龙环境中
    ql_path_markers = ['/ql/data/', '/ql/config/', '/ql/', '/.ql/']
    in_ql_env = False

    for path in ql_path_markers:
        if os.path.exists(path):
            in_ql_env = True
            break

    # 检测是否在GitHub Actions环境中
    in_github_env = os.environ.get("GITHUB_ACTIONS") == "true" or (os.environ.get("GH_PAT") and os.environ.get("GITHUB_REPOSITORY"))

    if in_ql_env:
        return "qinglong"
    elif in_github_env:
        return "github"
    else:
        return "unknown"

# ---------------- GitHub 变量写入函数 ----------------
def save_cookie_to_github_var(var_name: str, cookie: str):
    import requests as py_requests
    token = os.environ.get("GH_PAT")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        print("GH_PAT 或 GITHUB_REPOSITORY 未设置，跳过GitHub变量更新")
        return False

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json"
    }

    url_check = f"https://api.github.com/repos/{repo}/actions/variables/{var_name}"
    url_create = f"https://api.github.com/repos/{repo}/actions/variables"

    data = {"name": var_name, "value": cookie}

    response = py_requests.patch(url_check, headers=headers, json=data)
    if response.status_code == 204:
        print(f"GitHub: {var_name} 更新成功")
        return True
    elif response.status_code == 404:
        print(f"GitHub: {var_name} 不存在，尝试创建...")
        response = py_requests.post(url_create, headers=headers, json=data)
        if response.status_code == 201:
            print(f"GitHub: {var_name} 创建成功")
            return True
        else:
            print(f"GitHub创建失败: {response.status_code}, {response.text}")
            return False
    else:
        print(f"GitHub设置失败: {response.status_code}, {response.text}")
        return False

# ---------------- 青龙面板变量删除函数 ----------------
def delete_ql_env(var_name: str):
    """删除青龙面板中的指定环境变量"""
    try:
        print(f"查询要删除的环境变量: {var_name}")
        env_result = QLAPI.getEnvs({"searchValue": var_name})

        env_ids = []
        if env_result.get("code") == 200 and env_result.get("data"):
            for env in env_result.get("data"):
                if env.get("name") == var_name:
                    env_ids.append(env.get("id"))

        if env_ids:
            print(f"找到 {len(env_ids)} 个环境变量需要删除: {env_ids}")
            delete_result = QLAPI.deleteEnvs({"ids": env_ids})
            if delete_result.get("code") == 200:
                print(f"成功删除环境变量: {var_name}")
                return True
            else:
                print(f"删除环境变量失败: {delete_result}")
                return False
        else:
            print(f"未找到环境变量: {var_name}")
            return True
    except Exception as e:
        print(f"删除环境变量异常: {str(e)}")
        return False

# ---------------- 青龙面板变量更新函数 ----------------
def save_cookie_to_ql(var_name: str, cookie: str):
    """保存Cookie到青龙面板环境变量"""

    try:
        delete_result = delete_ql_env(var_name)
        if not delete_result:
            print("删除已有变量失败，但仍将尝试创建新变量")

        create_data = {
            "envs": [
                {
                    "name": var_name,
                    "value": cookie,
                    "remarks": "NodeSeek签到自动创建",
                    "status": 2  # 启用状态
                }
            ]
        }

        create_result = QLAPI.createEnv(create_data)
        if create_result.get("code") == 200:
            print(f"青龙面板环境变量 {var_name} 创建成功")
            return True
        else:
            print(f"青龙面板环境变量创建失败: {create_result}")
            return False
    except Exception as e:
        print(f"青龙面板环境变量操作异常: {str(e)}")
        return False

# ---------------- Docker Cookie 文件保存 ----------------
COOKIE_DIR = "./cookie"
COOKIE_FILE_PATH = f"{COOKIE_DIR}/NS_COOKIE.txt"
CF_CACHE_PATH = f"{COOKIE_DIR}/cf_clearance.json"

def save_cookie_to_file(cookie_str: str):
    """将Cookie保存到文件"""
    try:
        # 确保目录存在
        os.makedirs(os.path.dirname(COOKIE_FILE_PATH), exist_ok=True)
        with open(COOKIE_FILE_PATH, "w") as f:
            f.write(cookie_str)
        print(f"Cookie 已成功保存到文件: {COOKIE_FILE_PATH}")
        return True
    except Exception as e:
        print(f"保存Cookie到文件失败: {e}")
        return False

# ---------------- 统一变量保存函数 ----------------
def save_cookie(var_name: str, cookie: str):
    """根据当前环境保存Cookie到相应位置"""
    env_type = detect_environment()

    if env_type == "docker":
        print("检测到Docker环境，保存Cookie到文件...")
        return save_cookie_to_file(cookie)
    elif env_type == "qinglong":
        print("检测到青龙环境，保存变量到青龙面板...")
        return save_cookie_to_ql(var_name, cookie)
    elif env_type == "github":
        print("检测到GitHub环境，保存变量到GitHub Actions...")
        return save_cookie_to_github_var(var_name, cookie)
    else:
        print("未检测到支持的环境，跳过变量保存")
        return False

# ---------------- Cloudflare 挑战识别 ----------------
def _is_cloudflare_challenge(text: str) -> bool:
    if not text:
        return False
    t = text.lower()
    # 常见挑战页特征
    return ("just a moment" in t) or ("cf-chl" in t) or ("challenge" in t and "cloudflare" in t)


def _is_challenged(resp) -> bool:
    """判断响应是否被 Cloudflare 挑战拦下。"""
    if resp is None:
        return False
    try:
        if resp.headers.get("cf-mitigated"):
            return True
    except Exception:
        pass
    return resp.status_code == 403 and _is_cloudflare_challenge(resp.text)

# ---------------- Cloudflare 通行证 ----------------
def _load_cf_cache() -> Tuple[Optional[str], Optional[str]]:
    """读取本地缓存的 (cf_clearance, UA)，过期或不存在返回 (None, None)。"""
    try:
        with open(CF_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception:
        return None, None
    clearance, ua, ts = data.get("clearance"), data.get("ua"), data.get("ts") or 0
    if clearance and ua and (time.time() - ts) < CF_CACHE_TTL:
        return clearance, ua
    return None, None


def _save_cf_cache(clearance: str, ua: str):
    try:
        os.makedirs(COOKIE_DIR, exist_ok=True)
        with open(CF_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"clearance": clearance, "ua": ua, "ts": time.time()}, f)
    except Exception as e:
        print(f"[CF] 通行证缓存写入失败: {e}")


def _launch_browser():
    """启动 CloakBrowser 上下文，未安装时返回 None。"""
    if not BROWSER_ENABLED:
        print("[CF] NS_BROWSER=0，已禁用浏览器流程")
        return None
    try:
        from cloakbrowser import launch_context
    except Exception as e:
        print(f"[CF] 未安装 CloakBrowser 浏览器仿真环境（pip install cloakbrowser）：{e}")
        return None
    try:
        return launch_context(headless=True, proxy=NS_PROXY or None)
    except Exception as e:
        print(f"[CF] 启动浏览器失败：{e}")
        return None


def browser_fetch_cf() -> Tuple[Optional[str], Optional[str]]:
    """用【干净】的浏览器上下文过一次 CF，取回 cf_clearance 与配套 UA。

    切记不要向该上下文注入任何站点 Cookie：NodeSeek 的 WAF 对携带失效 session 的
    请求一律下发挑战，注入旧 Cookie 会让浏览器永远停在 "Just a moment" 页。
    """
    context = _launch_browser()
    if context is None:
        return None, None

    page = None
    try:
        print("[CF] 启动浏览器获取 Cloudflare 通行证...")
        page = context.new_page()
        page.goto(SIGNIN_PAGE, timeout=60 * 1000)
        try:
            page.wait_for_load_state("networkidle", timeout=60 * 1000)
        except Exception:
            pass
        clearance = None
        deadline = time.time() + 40
        while time.time() < deadline:
            clearance = next((c.get("value") for c in (context.cookies() or [])
                              if c.get("name") == "cf_clearance"), None)
            if clearance:
                break
            time.sleep(3)
        ua = None
        try:
            ua = page.evaluate("()=>navigator.userAgent")
        except Exception:
            pass
        if clearance and ua:
            print("[CF] 已取得 Cloudflare 通行证")
            _save_cf_cache(clearance, ua)
            return clearance, ua
        print("[CF] 未能取得 cf_clearance（可能仍卡在挑战页）")
        return None, None
    except Exception as e:
        print(f"[CF] 获取通行证异常：{e}")
        return None, None
    finally:
        try:
            if page:
                page.close()
        except Exception:
            pass
        try:
            context.close()
        except Exception:
            pass


def ns_request(method: str, url: str, ns_cookie: str, json_data=None, timeout: int = 25):
    """带 CF 通行证访问 NodeSeek。返回 (response, 被挑战?, 异常)。

    curl 无法执行 JS，独力过不了 Cloudflare 的挑战（换多少个 TLS 指纹都一样），
    必须借助浏览器取得的 cf_clearance（且 UA 必须与取证时一致，否则通行证无效）。
    这里先用缓存的通行证直连，只有真的被挑战时才启动浏览器现取，省掉大部分开销。
    """
    last_resp = None
    for attempt in (1, 2):
        if attempt == 1:
            clearance, ua = _load_cf_cache()
        else:
            print("[CF] 请求被 Cloudflare 挑战，启动浏览器刷新通行证后重试...")
            clearance, ua = browser_fetch_cf()
            if not clearance:
                break
        cookie = f"cf_clearance={clearance}; {ns_cookie}" if clearance else ns_cookie
        headers = {
            'User-Agent': ua or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                               "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            'origin': "https://www.nodeseek.com",
            'referer': "https://www.nodeseek.com/board",
            'Content-Type': 'application/json',
            'Cookie': cookie,
        }
        try:
            resp = requests.request(method, url, headers=headers, json=json_data,
                                    impersonate=IMPERSONATE_VERSION, timeout=timeout,
                                    proxies=PROXIES)
        except Exception as e:
            return None, False, e
        last_resp = resp
        if not _is_challenged(resp):
            return resp, False, None
    # 仍被挑战：通常意味着 Cookie 里的 session 已失效（NodeSeek 会挑战携带无效 session 的请求）
    return last_resp, True, None

# ---------------- 验证码 ----------------
def solve_captcha(solver_type: str, api_base_url: str, client_key: str) -> Tuple[Optional[str], str]:
    """调用验证码服务解出 Turnstile 令牌，返回 (token, 失败原因)。成功时原因为空。"""
    if not client_key:
        return None, "未配置验证码密钥（CLIENTT_KEY）；账密登录必须配验证码服务"
    solver_type = (solver_type or "yescaptcha").lower()
    try:
        if solver_type in ("2captcha", "twocaptcha"):
            # 2Captcha 新版 API 与 YesCaptcha 同为 anti-captcha 协议，复用同一解决器
            base_url = api_base_url or "https://api.2captcha.com"
            print(f"正在使用 2Captcha 解决验证码（节点：{base_url}）...")
            solver = YesCaptchaSolver(api_base_url=base_url, client_key=client_key,
                                      soft_id=None, proxies=PROXIES)
        elif solver_type in ("turnstile", "cloudfreed"):
            # 自建 CloudFreed / cloudflyer 服务
            if not api_base_url:
                return None, "SOLVER_TYPE=turnstile 需要配置 API_BASE_URL（CloudFreed 服务地址）"
            print(f"正在使用 CloudFreed 解决验证码（节点：{api_base_url}）...")
            solver = TurnstileSolver(api_base_url=api_base_url, client_key=client_key)
        else:
            base_url = api_base_url or "https://api.yescaptcha.com"
            print(f"正在使用 YesCaptcha 解决验证码（节点：{base_url}）...")
            solver = YesCaptchaSolver(api_base_url=base_url, client_key=client_key,
                                      proxies=PROXIES)
        token = solver.solve(url=SIGNIN_PAGE, sitekey=SITEKEY, verbose=True)
        if not token:
            return None, "验证码解析失败（检查服务类型/密钥/余额/节点）"
        return token, ""
    except (YesCaptchaSolverError, TurnstileSolverError) as e:
        return None, f"验证码服务错误：{e}"
    except Exception as e:
        return None, f"验证码服务异常：{e}"

# ---------------- 账密登录（浏览器仿真） ----------------
# NodeSeek 已改版：/api/account/signIn 除了验证码令牌，还要前端 preLogin 模块按指纹算出的
# x-integrity-token，纯 HTTP 请求造不出来，因此账密登录必须在真实浏览器里跑。
BROWSER_FLOW_JS = r"""
async ({token, username, password, statsDays, nsRandom}) => {
    const out = {phase: 'start'};
    // 复用前端 preLogin 模块构造鉴权头（首次只有指纹算出的 x-integrity-token）
    let preMod = null;
    async function authHeaders() {
        try {
            const urls = performance.getEntriesByType('resource').map(e => e.name);
            const preUrl = urls.find(u => /\/assets\/preLogin-[^/]*\.js/.test(u));
            if (!preMod) preMod = await import(preUrl);
            return await preMod.g();
        } catch (e) { out.vErr = String(e); return {}; }
    }
    // 1) 登录（与前端一致：请求头带上 x-integrity-token）
    let vh = await authHeaders();
    out.vKeysLogin = Object.keys(vh);
    const lr = await fetch('/api/account/signIn', {
        method: 'POST', credentials: 'include',
        headers: Object.assign({'Content-Type': 'application/json', 'x-captcha-token': token, 'x-captcha-source': 'turnstile'}, vh),
        body: JSON.stringify({username: username, password: password})
    });
    out.loginStatus = lr.status;
    const sec = lr.headers.get('x-security-token');
    const csrf = lr.headers.get('x-csrf-token');
    out.hasSec = !!sec;
    try { out.loginBody = await lr.json(); } catch (e) { out.loginBody = null; }
    if (!out.loginBody || !out.loginBody.success) { out.phase = 'login-fail'; return out; }
    // 2) 像前端 postLogin 一样把令牌写入 localStorage
    try { if (sec) localStorage.setItem('security_token', sec); } catch (e) {}
    try { if (csrf) localStorage.setItem('csrf_token', csrf); } catch (e) {}
    // 3) 重新构造鉴权头（此时含 x-security-token + x-integrity-token）
    vh = await authHeaders();
    out.vKeys = Object.keys(vh);
    // 4) 签到
    const ar = await fetch('/api/attendance?random=' + nsRandom, {
        method: 'POST', credentials: 'include',
        headers: Object.assign({'Content-Type': 'application/json'}, vh), body: '{}'
    });
    out.attStatus = ar.status;
    try { out.attBody = await ar.json(); } catch (e) { out.attBody = null; }
    // 5) 收益统计（积分流水分页）
    try {
        const minMs = Date.now() - statsDays * 86400 * 1000;
        let total = 0, cnt = 0, page = 1, stop = false;
        while (page <= 20 && !stop) {
            const cr = await fetch('/api/account/credit/page-' + page, {credentials: 'include', headers: vh});
            let cb = null; try { cb = await cr.json(); } catch (e) {}
            if (!cb || !cb.success || !cb.data || !cb.data.length) break;
            for (const rec of cb.data) {
                const amt = rec[0], desc = rec[2], ts = rec[3];
                const t = new Date(ts).getTime();
                if (t < minMs) { stop = true; continue; }
                if (typeof desc === 'string' && desc.indexOf('签到收益') >= 0 && desc.indexOf('鸡腿') >= 0) { total += amt; cnt++; }
            }
            page++;
        }
        out.stats = {total: total, cnt: cnt};
    } catch (e) { out.statsErr = String(e); }
    out.phase = 'done';
    return out;
}
"""


def browser_signin(user: str, password: str, solver_type: str, api_base_url: str,
                   client_key: str, ns_random: str, stats_days: int):
    """账密 → 浏览器仿真：登录 + 签到 + 收益统计，全程在浏览器内完成。

    返回 (结果状态, 消息, 收益统计dict 或 None, 登录成功取得的会话Cookie 或 None)。
    """
    token, reason = solve_captcha(solver_type, api_base_url, client_key)
    if not token:
        return "loginfail", f"登录失败：{reason}", None, None

    context = _launch_browser()
    if context is None:
        return "loginfail", "登录失败：浏览器仿真环境不可用（pip install cloakbrowser）", None, None

    page = None
    try:
        print("[浏览器仿真] 启动浏览器登录并签到...")
        page = context.new_page()
        page.goto(SIGNIN_PAGE, timeout=60 * 1000)
        try:
            page.wait_for_load_state("networkidle", timeout=60 * 1000)
        except Exception:
            pass

        res = page.evaluate(BROWSER_FLOW_JS, {
            "token": token, "username": user, "password": password,
            "statsDays": int(stats_days or 30), "nsRandom": ns_random,
        }) or {}
        print(f"[浏览器仿真] 登录HTTP={res.get('loginStatus')} hasSecToken={res.get('hasSec')} "
              f"登录头={res.get('vKeysLogin')} 鉴权头={res.get('vKeys')} vErr={res.get('vErr')} "
              f"签到HTTP={res.get('attStatus')}")

        login_body = res.get("loginBody") or {}
        if res.get("phase") == "login-fail" or not login_body.get("success"):
            msg = login_body.get("message") or f"HTTP {res.get('loginStatus')}"
            return "loginfail", f"登录失败：{msg}", None, None

        # 风控：登录被重定向到邮箱验证 → 拿不到会话，给出明确提示
        redirect = str(login_body.get("redirect") or "")
        if "emailSignIn" in redirect or "email" in redirect.lower():
            print(f"[浏览器仿真] 登录被风控要求邮箱验证：redirect={redirect}")
            return ("loginfail",
                    "登录被风控拦截：NodeSeek 要求邮箱验证码（常因机房 IP 触发）。"
                    "请改用现成 Cookie 签到，或配置 NS_PROXY 走干净 IP 后重试。", None, None)

        # 登录真正成功：从浏览器 cookie 仓库取出会话 Cookie（供回写复用）
        session_cookie = None
        try:
            pairs = {c.get("name"): c.get("value") for c in (context.cookies() or [])
                     if "nodeseek.com" in (c.get("domain") or "") and c.get("name")}
            # cf_clearance 归通行证缓存单独保管，不混进业务 Cookie
            clearance = pairs.pop("cf_clearance", None)
            if clearance:
                try:
                    _save_cf_cache(clearance, page.evaluate("()=>navigator.userAgent"))
                    print("[浏览器仿真] 已同步刷新 Cloudflare 通行证")
                except Exception:
                    pass
            if pairs:
                session_cookie = "; ".join(f"{k}={v}" for k, v in pairs.items())
                print(f"[浏览器仿真] 登录成功，取得会话Cookie字段：{list(pairs.keys())}")
        except Exception as e:
            print(f"[浏览器仿真] 读取浏览器Cookie失败：{e}")

        att = res.get("attBody") or {}
        amsg = att.get("message") or ""
        print(f"[浏览器仿真] 签到响应：HTTP {res.get('attStatus')}，message={amsg}")
        if "鸡腿" in amsg or att.get("success"):
            result = "success"
        elif "已完成" in amsg or "已经签到" in amsg or "已签到" in amsg:
            result = "already"
        else:
            result = "fail"

        stats = None
        s = res.get("stats")
        if isinstance(s, dict):
            cnt = int(s.get("cnt") or 0)
            total = s.get("total") or 0
            stats = {
                "total_amount": total,
                "average": round(total / cnt, 2) if cnt else 0,
                "days_count": cnt,
                "records": [],
                "period": "今天" if int(stats_days or 30) == 1 else f"近{stats_days}天",
            }
        return result, (amsg or "签到完成"), stats, session_cookie
    except Exception as e:
        print(f"[浏览器仿真] 流程异常：{e}")
        return "error", f"浏览器流程异常：{e}", None, None
    finally:
        try:
            if page:
                page.close()
        except Exception:
            pass
        try:
            context.close()
        except Exception:
            pass

# ---------------- 签到逻辑 ----------------
def sign(ns_cookie, ns_random):
    if not ns_cookie:
        return "invalid", "无有效Cookie"

    try:
        url = f"{ATTENDANCE_API}?random={ns_random}"
        response, challenged, req_err = ns_request("POST", url, ns_cookie, json_data={})
        if req_err is not None:
            return "error", f"请求异常: {req_err}"
        if response is None:
            return "error", "请求失败：无响应"
        if challenged:
            # 持有效通行证仍被挑战 → Cookie 里的 session 已失效，交给账密登录刷新
            return "invalid", "Cookie 已失效（请求被 Cloudflare 挑战），需重新登录"
        if response.status_code == 403:
            return "forbidden", "403 Forbidden"
        data = response.json()
        msg = data.get("message", "")
        if "鸡腿" in msg or data.get("success"):
            return "success", msg
        elif "已完成签到" in msg:
            return "already", msg
        elif data.get("status") == 404:
            return "invalid", msg
        return "fail", msg
    except Exception as e:
        return "error", str(e)

# ---------------- 查询签到收益统计函数 ----------------
def get_signin_stats(ns_cookie, days=30):
    """查询前days天内的签到收益统计"""
    if not ns_cookie:
        return None, "无有效Cookie"

    if days <= 0:
        days = 1

    try:
        # 使用UTC+8时区（上海时区）
        shanghai_tz = ZoneInfo("Asia/Shanghai")
        now_shanghai = datetime.now(shanghai_tz)

        # 计算查询开始时间：当前时间减去指定天数
        query_start_time = now_shanghai - timedelta(days=days)

        # 获取多页数据以确保覆盖指定天数内的所有数据
        all_records = []
        page = 1

        while page <= 20:  # 最多查询20页，防止无限循环
            url = f"{CREDIT_API}{page}"
            response, challenged, req_err = ns_request("GET", url, ns_cookie)
            if req_err is not None:
                return None, f"请求异常: {req_err}"
            if response is None:
                return None, "请求失败：无响应"
            if challenged:
                return None, "查询被 Cloudflare 挑战（Cookie 可能已失效）"

            data = response.json()

            if not data.get("success") or not data.get("data"):
                break

            records = data.get("data", [])
            if not records:
                break

            # 检查最后一条记录的时间，如果超出查询范围就停止
            last_record_time = datetime.fromisoformat(
                records[-1][3].replace('Z', '+00:00'))
            last_record_time_shanghai = last_record_time.astimezone(shanghai_tz)
            if last_record_time_shanghai < query_start_time:
                # 只添加在查询范围内的记录
                for record in records:
                    record_time = datetime.fromisoformat(
                        record[3].replace('Z', '+00:00'))
                    record_time_shanghai = record_time.astimezone(shanghai_tz)
                    if record_time_shanghai >= query_start_time:
                        all_records.append(record)
                break
            else:
                all_records.extend(records)

            page += 1
            time.sleep(0.5)

        # 筛选指定天数内的签到收益记录
        signin_records = []
        for record in all_records:
            amount, balance, description, timestamp = record
            record_time = datetime.fromisoformat(
                timestamp.replace('Z', '+00:00'))
            record_time_shanghai = record_time.astimezone(shanghai_tz)

            # 只统计指定天数内的签到收益
            if (record_time_shanghai >= query_start_time and
                    "签到收益" in description and "鸡腿" in description):
                signin_records.append({
                    'amount': amount,
                    'date': record_time_shanghai.strftime('%Y-%m-%d'),
                    'description': description
                })

        # 生成时间范围描述
        period_desc = f"近{days}天"
        if days == 1:
            period_desc = "今天"

        if not signin_records:
            return {
                'total_amount': 0,
                'average': 0,
                'days_count': 0,
                'records': [],
                'period': period_desc,
            }, f"查询成功，但没有找到{period_desc}的签到记录"

        # 统计数据
        total_amount = sum(record['amount'] for record in signin_records)
        days_count = len(signin_records)
        average = round(total_amount / days_count, 2) if days_count > 0 else 0

        stats = {
            'total_amount': total_amount,
            'average': average,
            'days_count': days_count,
            'records': signin_records,
            'period': period_desc
        }

        return stats, "查询成功"

    except Exception as e:
        return None, f"查询异常: {str(e)}"

# ---------------- 显示签到统计信息 ----------------
def print_signin_stats(stats, account_name):
    """打印签到统计信息"""
    if not stats:
        return

    print(f"\n==== {account_name} 签到收益统计 ({stats['period']}) ====")
    print(f"签到天数: {stats['days_count']} 天")
    print(f"总获得鸡腿: {stats['total_amount']} 个")
    print(f"平均每日鸡腿: {stats['average']} 个")


# ---------------- 主流程 ----------------
if __name__ == "__main__":
    solver_type = _get_env_str("SOLVER_TYPE", "turnstile")
    api_base_url = _get_env_str("API_BASE_URL", "")
    client_key = _get_env_str("CLIENTT_KEY", "")
    ns_random = "true" if _get_env_bool("NS_RANDOM", True) else "false"
    stats_days = _get_env_int("NS_STATS_DAYS", 30)
    # 定时触发后随机延迟 0~N 分钟再签到，避免每天固定时刻请求
    random_delay = _get_env_int("NS_RANDOM_DELAY", 0)
    # 多账号之间随机等待 1~N 秒
    account_delay = _get_env_int("NS_ACCOUNT_DELAY", 0)

    env_type = detect_environment()
    print(f"当前运行环境: {env_type}")
    if NS_PROXY:
        print(f"已启用代理: {NS_PROXY}")

    if random_delay > 0:
        delay = random.randint(0, random_delay * 60)
        if delay > 0:
            print(f"随机延迟 {delay} 秒（{round(delay / 60, 1)} 分钟）后开始签到...")
            time.sleep(delay)

    accounts = []

    def _get_account(suffix: str):
        """读取账号配置：使用 NS_USER*/NS_PASS*（带 NS_ 前缀，避免与系统变量 USER 冲突）。"""
        return os.getenv(f"NS_USER{suffix}"), os.getenv(f"NS_PASS{suffix}")

    # 先收集账号密码配置
    user, password = _get_account("")
    if user and password:
        accounts.append({"user": user, "password": password})

    index = 1
    while True:
        user, password = _get_account(str(index))
        if user and password:
            accounts.append({"user": user, "password": password})
            index += 1
        else:
            break

    # 读取现有Cookie
    all_cookies = ""
    if env_type == "docker":
        print(f"Docker环境，尝试从 {COOKIE_FILE_PATH} 读取Cookie...")
        if os.path.exists(COOKIE_FILE_PATH):
            try:
                with open(COOKIE_FILE_PATH, "r") as f:
                    all_cookies = f.read().strip()
                print("成功从文件加载Cookie。")
            except Exception as e:
                print(f"从文件读取Cookie失败: {e}")
        else:
            print("Cookie文件不存在，将使用空Cookie。")
    else:
        all_cookies = os.getenv("NS_COOKIE", "")

    # 多账号 Cookie 支持 & 与换行两种分隔
    cookie_list = []
    for chunk in all_cookies.replace("\r", "\n").split("\n"):
        for c in chunk.split("&"):
            c = c.strip()
            if c:
                cookie_list.append(c)

    print(f"共发现 {len(accounts)} 个账户配置，{len(cookie_list)} 个现有Cookie")

    if len(accounts) == 0 and len(cookie_list) > 0:
        for i in range(len(cookie_list)):
            accounts.append({"user": "", "password": ""})

    max_count = max(len(accounts), len(cookie_list))

    while len(accounts) < max_count:
        accounts.append({"user": "", "password": ""})

    while len(cookie_list) < max_count:
        cookie_list.append("")

    cookies_updated = False
    notify_lines = []

    for i in range(max_count):
        account_index = i + 1
        account = accounts[i]
        user = account["user"]
        password = account["password"]
        cookie = cookie_list[i] if i < len(cookie_list) else ""

        display_user = user if user else f"账号{account_index}"

        # 多账号随机间隔：签完上一个账号后随机等待 1~N 秒再签下一个
        if i > 0 and account_delay > 0:
            gap = random.randint(1, account_delay)
            print(f"多账号随机间隔，等待 {gap} 秒后签下一个账号...")
            time.sleep(gap)

        print(f"\n==== 账号 {display_user} 开始签到 ====")

        stats = None
        if cookie:
            result, msg = sign(cookie, ns_random)
        else:
            result, msg = "invalid", "无Cookie"

        used_cookie = cookie
        if result in ["success", "already"]:
            print(f"账号 {display_user} 签到成功: {msg}")
        else:
            print(f"签到失败或Cookie无效: {msg}")

            new_cookie = None
            if user and password:
                print("尝试用浏览器账密登录刷新 Cookie 并签到...")
                result, msg, stats, new_cookie = browser_signin(
                    user, password, solver_type, api_base_url, client_key, ns_random, stats_days
                )
            else:
                print(f"账号 {display_user} 无法重新登录: 未配置用户名或密码")

            # 统一回写刷新后的会话 Cookie
            if new_cookie and "session" in new_cookie:
                cookie_list[i] = new_cookie
                used_cookie = new_cookie
                cookies_updated = True
                print(f"账号 {display_user} 已取得并回写会话 Cookie")

            if result in ["success", "already"]:
                print(f"账号 {display_user} 签到成功: {msg}")
            else:
                print(f"账号 {display_user} 重新登录签到失败: {msg}")

        # 收益统计（浏览器路径已带回 stats；Cookie 路径在此查询）
        if stats is None and result in ["success", "already"] and used_cookie:
            print("正在查询签到收益统计...")
            stats, stats_msg = get_signin_stats(used_cookie, stats_days)
            if stats:
                print_signin_stats(stats, display_user)
            else:
                print(f"统计查询失败: {stats_msg}")

        status_emoji = "✅" if result in ["success", "already"] else "❌"
        line = f"{status_emoji} {display_user}：{msg}"
        if stats and stats.get("days_count"):
            line += (f"\n   └ {stats['period']}签到{stats['days_count']}天，"
                     f"共{stats['total_amount']}鸡腿，均{stats['average']}/天")
        notify_lines.append(line)

    if cookies_updated and cookie_list:
        print("\n==== 处理完毕，保存更新后的Cookie ====")
        all_cookies_new = "&".join([c for c in cookie_list if c.strip()])
        try:
            if save_cookie("NS_COOKIE", all_cookies_new):
                print("所有Cookie已成功保存")
            else:
                print("Cookie未保存（当前环境不支持保存或保存失败，详见上方日志）")
        except Exception as e:
            print(f"保存Cookie变量异常: {e}")

    # 汇总一次性通知，避免多账号刷屏
    if hadsend and notify_lines:
        try:
            send("NodeSeek 签到", "\n".join(notify_lines) +
                 f"\n\n🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        except Exception as e:
            print(f"发送通知失败: {e}")
