"""
Cookie 验证模块
用于检测用户提供的 Cookie 是否有效
"""

import asyncio
from typing import Optional, Dict, Tuple
from playwright.async_api import async_playwright
from loguru import logger


class CookieValidator:
    """
    Cookie 验证器
    
    功能：
    1. 使用提供的 Cookie 访问抖音
    2. 检测是否处于登录状态
    3. 返回验证结果和用户信息
    """
    
    def __init__(self, cookie: str, proxy: Optional[str] = None):
        self.cookie = cookie
        self.proxy = proxy
        self._playwright = None
        
    async def validate(self) -> Tuple[bool, str, Optional[Dict]]:
        """
        验证 Cookie 是否有效
        
        Returns:
            (是否有效, 状态信息, 用户信息字典)
        """
        if not self.cookie:
            return False, "Cookie 为空", None
        
        try:
            from utils.config import parse_cookie_string
            
            self._playwright = await async_playwright().start()
            
            # 启动浏览器
            browser_args = ["--disable-blink-features=AutomationControlled"]
            browser = await self._playwright.chromium.launch(
                headless=True,
                args=browser_args,
                proxy={"server": self.proxy} if self.proxy else None
            )
            
            # 创建上下文
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            )
            
            # 注入 Cookie
            cookies = parse_cookie_string(self.cookie)
            if not cookies:
                await browser.close()
                return False, "无法解析 Cookie", None
            
            await context.add_cookies(cookies)
            logger.info(f"已注入 {len(cookies)} 个 Cookie 进行验证")
            
            # 访问抖音首页
            page = await context.new_page()
            
            try:
                await page.goto("https://www.douyin.com", wait_until="domcontentloaded", timeout=15000)
                await asyncio.sleep(2)  # 等待页面加载
            except Exception as e:
                logger.warning(f"页面加载超时，但可能已足够验证: {e}")
            
            # 检测登录状态
            is_logged_in, user_info = await self._check_login_status(page)
            
            await browser.close()
            
            if is_logged_in:
                nickname = user_info.get("nickname", "未知用户")
                return True, f"Cookie 有效，已登录用户: {nickname}", user_info
            else:
                return False, "Cookie 无效或已过期，请重新获取", None
                
        except Exception as e:
            logger.error(f"验证 Cookie 时出错: {e}")
            return False, f"验证失败: {str(e)}", None
        finally:
            if self._playwright:
                await self._playwright.stop()
    
    async def _check_login_status(self, page) -> Tuple[bool, Optional[Dict]]:
        """
        检查页面是否处于登录状态
        
        Returns:
            (是否登录, 用户信息)
        """
        user_info = {}
        
        try:
            # 方法1: 检查是否有用户头像或用户名元素
            # 抖音登录后会有特定的用户相关元素
            user_selectors = [
                "[data-e2e='user-avatar']",
                ".user-avatar",
                "[class*='avatar']",
                "[class*='Avatar']",
            ]
            
            for selector in user_selectors:
                try:
                    element = await page.query_selector(selector)
                    if element:
                        user_info["has_avatar"] = True
                        break
                except:
                    continue
            
            # 方法2: 检查 localStorage 或 sessionStorage 中的用户信息
            try:
                local_storage = await page.evaluate("""() => {
                    const data = {};
                    for (let i = 0; i < localStorage.length; i++) {
                        const key = localStorage.key(i);
                        if (key && (key.includes('user') || key.includes('login') || key.includes('token'))) {
                            data[key] = localStorage.getItem(key);
                        }
                    }
                    return data;
                }""")
                
                if local_storage:
                    user_info["local_storage"] = local_storage
                    logger.debug(f"找到 localStorage 数据: {list(local_storage.keys())}")
            except Exception as e:
                logger.debug(f"读取 localStorage 失败: {e}")
            
            # 方法3: 检查页面中是否包含登录相关的文本
            page_content = await page.content()
            
            # 如果页面包含这些关键词，可能未登录
            not_logged_indicators = [
                "登录",
                "注册",
                "请登录",
                "登录后可",
            ]
            
            logged_indicators = [
                "退出登录",
                "个人中心",
                "我的主页",
            ]
            
            not_logged_count = sum(1 for indicator in not_logged_indicators if indicator in page_content)
            logged_count = sum(1 for indicator in logged_indicators if indicator in page_content)
            
            # 方法4: 尝试访问需要登录的 API
            try:
                # 访问用户主页 API，检查返回结果
                response = await page.evaluate("""async () => {
                    try {
                        const res = await fetch('/aweme/v1/web/user/profile/self/', {
                            method: 'GET',
                            credentials: 'include'
                        });
                        return { status: res.status, ok: res.ok };
                    } catch (e) {
                        return { error: e.message };
                    }
                }""")
                
                if response.get('ok') or response.get('status') == 200:
                    user_info["api_accessible"] = True
                    logger.info("API 访问成功，Cookie 有效")
                    return True, user_info
            except Exception as e:
                logger.debug(f"API 检测失败: {e}")
            
            # 综合判断
            # 如果找到用户头像且没有明显的未登录标识，认为已登录
            if user_info.get("has_avatar") and not_logged_count == 0:
                return True, user_info
            
            # 如果有登录标识
            if logged_count > 0:
                return True, user_info
            
            # 如果 localStorage 中有用户数据
            if user_info.get("local_storage"):
                return True, user_info
            
            return False, user_info
            
        except Exception as e:
            logger.error(f"检查登录状态时出错: {e}")
            return False, user_info


async def validate_cookie(cookie: str, proxy: Optional[str] = None) -> Tuple[bool, str, Optional[Dict]]:
    """
    便捷函数：验证 Cookie
    
    示例:
        is_valid, message, user_info = await validate_cookie("sessionid=xxx; ...")
    """
    validator = CookieValidator(cookie, proxy)
    return await validator.validate()
