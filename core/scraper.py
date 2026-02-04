"""
抖音用户视频数据抓取模块
使用 Playwright 模拟浏览器行为，拦截 API 响应获取视频数据
"""

import asyncio
import json
import re
import urllib.parse
from typing import Callable, Dict, List, Optional, Any
from dataclasses import dataclass
from playwright.async_api import async_playwright, Page, Browser, BrowserContext
from loguru import logger


@dataclass
class VideoInfo:
    """视频/图片作品信息数据结构"""
    aweme_id: str
    desc: str
    create_time: int
    author_name: str
    author_sec_uid: str
    cover_url: str
    video_url_no_watermark: str
    video_url_with_watermark: str
    duration: int
    statistics: Dict[str, int]  # 点赞、评论、分享、播放数
    is_image_work: bool = False  # 是否为图片作品
    image_urls: List[str] = None  # 图片 URL 列表（仅图片作品有效）
    work_type: str = "video"  # 作品类型：video 或 image
    
    def __post_init__(self):
        """初始化后处理"""
        if self.image_urls is None:
            self.image_urls = []


class DouyinScraper:
    """
    抖音数据抓取器
    
    功能：
    1. 启动 Playwright 浏览器并注入 stealth 脚本隐藏自动化特征
    2. 访问用户主页并拦截视频列表 API
    3. 自动翻页获取所有视频数据
    4. 解析无水印视频地址
    """
    
    # API 接口匹配模式
    API_PATTERN = "**/web/api/v1/web/aweme/post/**"
    
    def __init__(
        self,
        headless: bool = True,
        proxy: Optional[str] = None,
        cookie: Optional[str] = None,
        timeout: int = 30000,
        on_data_callback: Optional[Callable[[List[VideoInfo]], None]] = None,
        on_progress_callback: Optional[Callable[[int, int], None]] = None
    ):
        self.headless = headless
        self.proxy = proxy
        self.cookie = cookie  # Cookie 字符串
        self.timeout = timeout
        self.on_data_callback = on_data_callback
        self.on_progress_callback = on_progress_callback
        
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._captured_videos: List[VideoInfo] = []
        self._is_running = False
        self._playwright = None
        
    async def __aenter__(self):
        """异步上下文管理器入口"""
        await self.start()
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器出口"""
        await self.close()
        
    async def start(self):
        """启动浏览器"""
        logger.info("正在启动浏览器...")
        
        self._playwright = await async_playwright().start()
        
        # 浏览器启动配置
        browser_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-web-security",
            "--disable-features=IsolateOrigins,site-per-process",
        ]
        
        self.browser = await self._playwright.chromium.launch(
            headless=self.headless,
            args=browser_args,
            proxy={"server": self.proxy} if self.proxy else None
        )
        
        # 创建上下文
        context_options = {
            "viewport": {"width": 1920, "height": 1080},
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "locale": "zh-CN",
            "timezone_id": "Asia/Shanghai",
        }
        
        self.context = await self.browser.new_context(**context_options)
        
        # 注入 Cookie（如果提供）
        if self.cookie:
            await self._inject_cookies()
        
        # 注入 stealth 脚本隐藏自动化特征
        await self._inject_stealth_scripts()
        
        self.page = await self.context.new_page()
        self.page.set_default_timeout(self.timeout)
        
        logger.info("浏览器启动完成")
    
    async def _inject_cookies(self):
        """注入 Cookie 到浏览器上下文"""
        try:
            from utils.config import parse_cookie_string
            
            cookies = parse_cookie_string(self.cookie)
            if cookies:
                # 先访问抖音域名，才能添加 Cookie
                await self.context.add_cookies(cookies)
                logger.info(f"已注入 {len(cookies)} 个 Cookie")
                
                # 脱敏显示
                cookie_names = [c['name'] for c in cookies[:5]]
                logger.debug(f"Cookie 名称: {', '.join(cookie_names)}...")
            else:
                logger.warning("未解析到有效的 Cookie")
        except Exception as e:
            logger.error(f"注入 Cookie 失败: {e}")
        
    async def _inject_stealth_scripts(self):
        """注入 stealth 脚本隐藏自动化特征"""
        # 覆盖 navigator.webdriver 属性
        await self.context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
            
            // 覆盖 plugins
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5]
            });
            
            // 覆盖 languages
            Object.defineProperty(navigator, 'languages', {
                get: () => ['zh-CN', 'zh', 'en']
            });
            
            // 覆盖 permissions
            const originalQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (parameters) => (
                parameters.name === 'notifications' ?
                    Promise.resolve({ state: Notification.permission }) :
                    originalQuery(parameters)
            );
        """)
        
    async def _setup_api_interception(self):
        """设置 API 响应拦截"""
        if not self.page:
            logger.error("页面未创建，无法设置 API 拦截")
            return
            
        async def handle_route(route, request):
            url = request.url
            
            # 拦截视频列表 API
            if "aweme/post" in url or "/api/" in url:
                logger.debug(f"拦截到请求: {url[:100]}...")
                
                # 继续请求并获取响应
                try:
                    response = await route.fetch()
                    
                    # 只处理 JSON 响应
                    content_type = response.headers.get("content-type", "")
                    if "json" in content_type:
                        try:
                            body = await response.json()
                            
                            # 检查是否包含视频列表
                            if isinstance(body, dict) and ("aweme_list" in body or "list" in body):
                                videos = self._parse_api_response(body)
                                
                                if videos:
                                    self._captured_videos.extend(videos)
                                    logger.info(f"本次拦截获取到 {len(videos)} 个视频，总计 {len(self._captured_videos)} 个")
                                    
                                    # 触发数据回调
                                    if self.on_data_callback:
                                        self.on_data_callback(videos)
                        except Exception as e:
                            logger.debug(f"解析响应失败: {e}")
                    
                    await route.fulfill(response=response)
                except Exception as e:
                    logger.error(f"路由处理失败: {e}")
                    await route.continue_()
            else:
                await route.continue_()
                
        await self.page.route("**/*", handle_route)
        logger.info("API 拦截已设置")
        
    def _parse_api_response(self, data: Dict) -> List[VideoInfo]:
        """解析 API 响应数据"""
        videos = []
        
        if not isinstance(data, dict):
            return videos
        
        # 尝试不同的字段名
        aweme_list = data.get("aweme_list") or data.get("list") or data.get("data", [])
        
        if not isinstance(aweme_list, list):
            return videos
            
        for item in aweme_list:
            try:
                video_info = self._extract_video_info(item)
                if video_info:
                    videos.append(video_info)
            except Exception as e:
                logger.warning(f"解析视频信息失败: {e}")
                continue
                
        return videos
        
    def _extract_video_info(self, item: Dict) -> Optional[VideoInfo]:
        """从单个视频数据中提取信息"""
        aweme_id = item.get("aweme_id") or item.get("awemeId") or item.get("item_id")
        if not aweme_id:
            return None
            
        # 作者信息
        author = item.get("author") or item.get("user", {})
        author_name = author.get("nickname") or author.get("screen_name") or ""
        author_sec_uid = author.get("sec_uid") or author.get("secUid") or ""
        
        # 视频信息
        video = item.get("video", {})
        cover_url = ""
        video_url_no_watermark = ""
        video_url_with_watermark = ""
        duration = 0
        
        # 提取封面
        cover = video.get("cover") or video.get("origin_cover") or video.get("dynamic_cover", {})
        if cover:
            cover_url_list = cover.get("url_list") or cover.get("urlList", [])
            cover_url = cover_url_list[0] if cover_url_list else ""
            
        # 检测是否为图片作品
        is_image_work = False
        image_urls = []
        work_type = "video"
        
        # 检查是否有图片列表
        images = item.get("images") or item.get("image_list") or []
        if images and isinstance(images, list) and len(images) > 0:
            is_image_work = True
            work_type = "image"
            # 提取所有图片 URL
            for img in images:
                if isinstance(img, dict):
                    img_url_list = img.get("url_list") or img.get("urlList", [])
                    if img_url_list:
                        image_urls.append(img_url_list[0])
            logger.debug(f"检测到图片作品: {aweme_id}, 共 {len(image_urls)} 张图片")
        
        # 提取视频地址（如果不是图片作品）
        if not is_image_work:
            play_addr = video.get("play_addr") or video.get("playAddr", {})
            if play_addr:
                url_list = play_addr.get("url_list") or play_addr.get("urlList", [])
                if url_list:
                    video_url_with_watermark = url_list[0]
                    # 转换为无水印地址
                    video_url_no_watermark = self._convert_to_no_watermark(url_list[0])
                duration = play_addr.get("duration") or play_addr.get("duration", 0)
            
        # 统计数据
        statistics = item.get("statistics") or item.get("stats", {})
        stats = {
            "digg_count": statistics.get("digg_count") or statistics.get("like_count", 0),
            "comment_count": statistics.get("comment_count", 0),
            "share_count": statistics.get("share_count") or statistics.get("forward_count", 0),
            "play_count": statistics.get("play_count") or statistics.get("view_count", 0),
        }
        
        return VideoInfo(
            aweme_id=str(aweme_id),
            desc=item.get("desc") or item.get("description") or "",
            create_time=item.get("create_time") or item.get("createTime", 0),
            author_name=author_name,
            author_sec_uid=author_sec_uid,
            cover_url=cover_url,
            video_url_no_watermark=video_url_no_watermark,
            video_url_with_watermark=video_url_with_watermark,
            duration=duration,
            statistics=stats,
            is_image_work=is_image_work,
            image_urls=image_urls,
            work_type=work_type
        )
        
    def _convert_to_no_watermark(self, url: str) -> str:
        """将有水印视频地址转换为无水印地址"""
        if not url:
            return url
            
        # 替换 playwm 为 play
        if "playwm" in url:
            url = url.replace("playwm", "play")
        
        # 移除水印相关参数
        parsed = urllib.parse.urlparse(url)
        query_params = urllib.parse.parse_qs(parsed.query)
        
        # 移除可能导致水印的参数
        watermark_params = ["watermark", "wm", "logo"]
        for param in watermark_params:
            query_params.pop(param, None)
            
        # 重新构建 URL
        new_query = urllib.parse.urlencode(query_params, doseq=True)
        url = urllib.parse.urlunparse(parsed._replace(query=new_query))
        
        return url
        
    def _extract_sec_user_id(self, url: str) -> Optional[str]:
        """从各种抖音链接中提取 sec_user_id"""
        patterns = [
            r"user/([A-Za-z0-9_-]+)",
            r"sec_uid=([A-Za-z0-9_-]+)",
            r"share/user/([A-Za-z0-9_-]+)",
        ]
        
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
                
        return None
    
    async def _resolve_short_url(self, url: str) -> str:
        """
        解析短链接获取真实 URL
        
        如果是 v.douyin.com 短链接，通过访问获取重定向后的真实 URL
        """
        if "v.douyin.com" not in url:
            return url
            
        logger.info(f"正在解析短链接: {url}")
        
        try:
            # 使用 httpx 跟随重定向获取真实 URL
            import httpx
            async with httpx.AsyncClient(follow_redirects=True, timeout=10) as client:
                response = await client.get(url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                })
                final_url = str(response.url)
                logger.info(f"短链接解析结果: {final_url}")
                return final_url
        except Exception as e:
            logger.warning(f"解析短链接失败: {e}，使用原始链接")
            return url
        
    async def fetch_user_videos(self, user_url: str, max_videos: Optional[int] = None) -> List[VideoInfo]:
        """
        获取用户所有视频
        
        Args:
            user_url: 用户主页链接
            max_videos: 最大获取视频数量，None 表示获取全部
            
        Returns:
            视频信息列表
        """
        if not self.page:
            raise RuntimeError("浏览器未启动，请先调用 start()")
            
        self._captured_videos = []
        self._is_running = True
        
        # 先解析短链接
        resolved_url = await self._resolve_short_url(user_url)
        
        # 提取 sec_user_id
        sec_user_id = self._extract_sec_user_id(resolved_url)
        if not sec_user_id:
            # 直接使用解析后的 URL
            target_url = resolved_url
        else:
            target_url = f"https://www.douyin.com/user/{sec_user_id}"
            
        logger.info(f"正在访问用户主页: {target_url}")
        
        # 设置 API 拦截（在访问页面前）
        await self._setup_api_interception()
        
        # 访问页面 - 使用 load 而不是 networkidle 避免超时
        try:
            await self.page.goto(target_url, wait_until="load", timeout=60000)
            logger.info("页面加载完成")
        except Exception as e:
            logger.warning(f"页面加载等待超时，但可能已成功获取数据: {e}")
            # 如果已经有视频数据，继续执行
            if len(self._captured_videos) > 0:
                logger.info(f"已获取 {len(self._captured_videos)} 个视频，继续处理...")
            else:
                raise
        
        # 等待页面内容加载（使用多种选择器）
        selectors = [
            "[data-e2e='user-post-list']",
            "[data-e2e='user-tab']",
            ".user-tab",
            ".video-list",
            "[class*='video']",
            "[class*='Video']",
        ]
        
        page_loaded = False
        for selector in selectors:
            try:
                await self.page.wait_for_selector(selector, timeout=5000)
                logger.info(f"页面元素加载成功: {selector}")
                page_loaded = True
                break
            except:
                continue
        
        if not page_loaded:
            logger.warning("未找到预期的页面元素，继续尝试获取数据...")
        
        # 等待一些时间让初始 API 请求完成
        await asyncio.sleep(3)
        
        # 模拟滚动加载更多视频
        previous_count = 0
        no_change_count = 0
        max_no_change = 5  # 连续 5 次无变化则认为加载完成
        scroll_count = 0
        max_scrolls = 50  # 最大滚动次数
        
        while self._is_running and scroll_count < max_scrolls:
            current_count = len(self._captured_videos)
            
            # 检查是否达到最大数量
            if max_videos and current_count >= max_videos:
                logger.info(f"已达到最大视频数量限制: {max_videos}")
                break
                
            # 检查是否有新数据
            if current_count == previous_count:
                no_change_count += 1
                if no_change_count >= max_no_change:
                    logger.info("没有更多视频数据")
                    break
            else:
                no_change_count = 0
                previous_count = current_count
                
                # 触发进度回调
                if self.on_progress_callback:
                    self.on_progress_callback(current_count, max_videos or 0)
                    
            # 模拟滚动
            await self._simulate_scroll()
            scroll_count += 1
            
            # 等待加载
            await asyncio.sleep(2)
            
        self._is_running = False
        
        logger.info(f"共获取到 {len(self._captured_videos)} 个视频")
        return self._captured_videos
        
    async def _simulate_scroll(self):
        """模拟真实用户滚动行为"""
        if not self.page:
            return
            
        # 随机滚动距离
        scroll_distance = 800 + (hash(str(asyncio.get_event_loop().time())) % 400)
        
        try:
            await self.page.evaluate(f"""
                window.scrollBy({{
                    top: {scroll_distance},
                    behavior: 'smooth'
                }});
            """)
        except Exception as e:
            logger.debug(f"滚动失败: {e}")
        
    def stop(self):
        """停止抓取"""
        self._is_running = False
        logger.info("已发送停止信号")
        
    async def close(self):
        """关闭浏览器"""
        logger.info("正在关闭浏览器...")
        
        self._is_running = False
        
        if self.context:
            await self.context.close()
            self.context = None
            
        if self.browser:
            await self.browser.close()
            self.browser = None
            
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
            
        self.page = None
        
        logger.info("浏览器已关闭")


# 便捷函数
async def fetch_user_videos(
    user_url: str,
    headless: bool = True,
    proxy: Optional[str] = None,
    max_videos: Optional[int] = None,
    on_progress: Optional[Callable[[int, int], None]] = None
) -> List[VideoInfo]:
    """
    便捷函数：获取用户视频列表
    
    示例:
        videos = await fetch_user_videos("https://www.douyin.com/user/xxx")
    """
    async with DouyinScraper(
        headless=headless,
        proxy=proxy,
        on_progress_callback=on_progress
    ) as scraper:
        return await scraper.fetch_user_videos(user_url, max_videos)
