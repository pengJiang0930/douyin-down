"""
异步视频下载器模块
支持断点续传、并发控制、进度回调等功能
"""

import asyncio
import os
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
import time

import httpx
from loguru import logger


class DownloadStatus(Enum):
    """下载状态枚举"""
    PENDING = "pending"      # 等待下载
    DOWNLOADING = "downloading"  # 下载中
    PAUSED = "paused"        # 已暂停
    COMPLETED = "completed"  # 已完成
    FAILED = "failed"        # 下载失败
    CANCELLED = "cancelled"  # 已取消


@dataclass
class DownloadTask:
    """下载任务数据结构"""
    task_id: str
    url: str
    filepath: Path
    filename: str
    total_size: int = 0
    downloaded_size: int = 0
    status: DownloadStatus = DownloadStatus.PENDING
    error_message: str = ""
    retry_count: int = 0
    
    @property
    def progress(self) -> float:
        """计算下载进度"""
        if self.total_size <= 0:
            return 0.0
        return self.downloaded_size / self.total_size


@dataclass
class DownloadResult:
    """下载结果数据结构"""
    task_id: str
    success: bool
    filepath: Optional[Path]
    error_message: str = ""
    download_time: float = 0.0
    average_speed: float = 0.0  # bytes/s


class AsyncDownloader:
    """
    异步视频下载器
    
    功能：
    1. 支持 HTTP/HTTPS 视频下载
    2. 断点续传
    3. 并发控制
    4. 进度回调
    5. 自动重试
    """
    
    def __init__(
        self,
        output_dir: str = "./downloads",
        concurrency: int = 5,
        chunk_size: int = 8192,
        max_retries: int = 3,
        timeout: int = 60,
        proxy: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None
    ):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        self.concurrency = concurrency
        self.chunk_size = chunk_size
        self.max_retries = max_retries
        self.timeout = timeout
        self.proxy = proxy
        
        # 默认请求头
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "*/*",
            "Accept-Encoding": "identity",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://www.douyin.com/",
        }
        
        # 任务管理
        self._tasks: Dict[str, DownloadTask] = {}
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._is_running = False
        self._is_paused = False
        
        # 回调函数
        self.on_progress: Optional[Callable[[str, int, int, float], None]] = None
        self.on_complete: Optional[Callable[[DownloadResult], None]] = None
        self.on_error: Optional[Callable[[str, str], None]] = None
        
    async def __aenter__(self):
        """异步上下文管理器入口"""
        self._semaphore = asyncio.Semaphore(self.concurrency)
        self._is_running = True
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器出口"""
        await self.stop()
        
    async def stop(self):
        """停止所有下载任务"""
        self._is_running = False
        self._is_paused = False
        logger.info("下载器已停止")
        
    def pause(self):
        """暂停下载"""
        self._is_paused = True
        logger.info("下载已暂停")
        
    def resume(self):
        """恢复下载"""
        self._is_paused = False
        logger.info("下载已恢复")
        
    def add_task(
        self,
        task_id: str,
        url: str,
        filename: Optional[str] = None,
        subfolder: Optional[str] = None,
        skip_existing: bool = True
    ) -> Optional[DownloadTask]:
        """
        添加下载任务
        
        Args:
            task_id: 任务唯一标识
            url: 下载链接
            filename: 文件名（不含扩展名），None 则自动提取
            subfolder: 子文件夹名称
            skip_existing: 是否跳过已存在的文件
            
        Returns:
            下载任务对象，如果文件已存在则返回 None
        """
        # 确定保存路径
        save_dir = self.output_dir
        if subfolder:
            save_dir = save_dir / subfolder
            save_dir.mkdir(parents=True, exist_ok=True)
        
        # 确定文件名
        if not filename:
            filename = self._extract_filename_from_url(url)
        
        # 根据 URL 自动检测文件扩展名
        file_ext = self._detect_file_extension(url)
        if not filename.endswith(file_ext):
            filename += file_ext
            
        filepath = save_dir / filename
        
        # 检查文件是否已存在
        if skip_existing and filepath.exists():
            file_size = filepath.stat().st_size
            if file_size > 0:
                logger.info(f"文件已存在，跳过下载: {filepath} ({file_size} 字节)")
                # 不添加到任务列表，直接返回 None
                return None  # 返回 None 表示不需要下载
        
        task = DownloadTask(
            task_id=task_id,
            url=url,
            filepath=filepath,
            filename=filename
        )
        
        self._tasks[task_id] = task
        logger.info(f"添加下载任务: {task_id} -> {filepath}")
        print(f"[DEBUG] 添加任务: {task_id}, URL: {url[:50]}..., 路径: {filepath}")
        
        return task
        
    def _extract_filename_from_url(self, url: str) -> str:
        """从 URL 中提取文件名"""
        from urllib.parse import urlparse
        parsed = urlparse(url)
        path = parsed.path
        filename = os.path.basename(path)
        
        # 清理文件名
        if not filename or '.' not in filename:
            filename = f"video_{int(time.time())}"
        else:
            # 移除扩展名
            filename = os.path.splitext(filename)[0]
            
        return filename[:50]  # 限制长度
        
    def _detect_file_extension(self, url: str) -> str:
        """
        根据 URL 检测文件扩展名
        
        Args:
            url: 文件 URL
            
        Returns:
            文件扩展名（包含点号）
        """
        from urllib.parse import urlparse
        
        # 从 URL 路径中提取扩展名
        parsed = urlparse(url)
        path = parsed.path.lower()
        
        # 图片格式
        image_extensions = ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp']
        # 视频格式
        video_extensions = ['.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.webm']
        
        # 检查 URL 中是否包含已知的扩展名
        for ext in image_extensions + video_extensions:
            if ext in path:
                return ext
        
        # 根据 URL 特征判断
        # 抖音图片 URL 通常包含特定的标识
        if 'tos-cn' in url and ('image' in url or 'img' in url):
            return '.jpg'
        
        # 默认返回 mp4
        return '.mp4'
        
    async def download(self, task_id: str) -> DownloadResult:
        """
        执行单个下载任务
        
        Args:
            task_id: 任务 ID
            
        Returns:
            下载结果
        """
        if task_id not in self._tasks:
            return DownloadResult(
                task_id=task_id,
                success=False,
                filepath=None,
                error_message="任务不存在"
            )
            
        task = self._tasks[task_id]
        task.status = DownloadStatus.DOWNLOADING
        
        start_time = time.time()
        
        async with self._semaphore:
            for attempt in range(self.max_retries):
                try:
                    result = await self._download_with_resume(task)
                    
                    if result.success:
                        task.status = DownloadStatus.COMPLETED
                        
                        # 触发完成回调
                        if self.on_complete:
                            self.on_complete(result)
                            
                        return result
                        
                except Exception as e:
                    task.retry_count += 1
                    task.error_message = str(e)
                    logger.warning(f"任务 {task_id} 第 {attempt + 1} 次下载失败: {e}")
                    
                    if attempt < self.max_retries - 1:
                        await asyncio.sleep(2 ** attempt)  # 指数退避
                    else:
                        task.status = DownloadStatus.FAILED
                        
                        if self.on_error:
                            self.on_error(task_id, str(e))
                            
        # 所有重试都失败
        return DownloadResult(
            task_id=task_id,
            success=False,
            filepath=None,
            error_message=task.error_message,
            download_time=time.time() - start_time
        )
        
    async def _download_with_resume(self, task: DownloadTask) -> DownloadResult:
        """支持断点续传的下载"""
        start_time = time.time()
        
        # 检查是否支持断点续传
        downloaded_size = 0
        if task.filepath.exists():
            downloaded_size = task.filepath.stat().st_size
            task.downloaded_size = downloaded_size
            
        # 构建请求头
        headers = self.headers.copy()
        use_resume = False
        if downloaded_size > 0:
            headers["Range"] = f"bytes={downloaded_size}-"
            use_resume = True
            logger.info(f"任务 {task.task_id} 尝试从 {downloaded_size} 字节处继续下载")
        
        # 创建 HTTP 客户端
        client_kwargs = {
            "timeout": httpx.Timeout(self.timeout),
            "follow_redirects": True
        }
        if self.proxy:
            client_kwargs["proxy"] = self.proxy
        
        async with httpx.AsyncClient(**client_kwargs) as client:
            # 发送请求，处理 416 错误
            response = await self._send_request_with_retry(client, task, headers, use_resume)
            
            # 获取文件总大小
            if "Content-Range" in response.headers:
                content_range = response.headers["Content-Range"]
                task.total_size = int(content_range.split("/")[-1])
            else:
                content_length = response.headers.get("Content-Length")
                if content_length:
                    task.total_size = int(content_length) + downloaded_size
                else:
                    task.total_size = 0
            
            # 打开文件（追加模式用于断点续传）
            mode = "ab" if downloaded_size > 0 else "wb"
            
            with open(task.filepath, mode) as f:
                async for chunk in response.aiter_bytes(chunk_size=self.chunk_size):
                    # 检查暂停状态
                    while self._is_paused:
                        task.status = DownloadStatus.PAUSED
                        await asyncio.sleep(0.5)
                        
                    if not self._is_running:
                        task.status = DownloadStatus.CANCELLED
                        return DownloadResult(
                            task_id=task.task_id,
                            success=False,
                            filepath=None,
                            error_message="下载被取消"
                        )
                        
                    f.write(chunk)
                    task.downloaded_size += len(chunk)
                    
                    # 触发进度回调
                    if self.on_progress:
                        self.on_progress(
                            task.task_id,
                            task.downloaded_size,
                            task.total_size,
                            task.progress
                        )
                    
        # 计算下载统计
        download_time = time.time() - start_time
        average_speed = task.downloaded_size / download_time if download_time > 0 else 0
        
        return DownloadResult(
            task_id=task.task_id,
            success=True,
            filepath=task.filepath,
            download_time=download_time,
            average_speed=average_speed
        )
        
    async def _send_request_with_retry(
        self, 
        client: httpx.AsyncClient, 
        task: DownloadTask, 
        headers: dict,
        use_resume: bool
    ) -> httpx.Response:
        """发送请求，处理 416 错误后重试"""
        try:
            response = await client.send(
                client.build_request("GET", task.url, headers=headers),
                stream=True
            )
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 416 and use_resume:
                logger.warning(f"任务 {task.task_id} 断点续传失败（416），尝试重新下载")
                # 删除已存在的文件，重新下载
                if task.filepath.exists():
                    task.filepath.unlink()
                # 移除 Range 头，重新请求
                headers.pop("Range", None)
                response = await client.send(
                    client.build_request("GET", task.url, headers=headers),
                    stream=True
                )
                response.raise_for_status()
                return response
            else:
                raise
        
    async def download_all(
        self,
        task_ids: Optional[List[str]] = None
    ) -> List[DownloadResult]:
        """
        批量下载所有任务
        
        Args:
            task_ids: 指定任务 ID 列表，None 则下载所有任务
            
        Returns:
            下载结果列表
        """
        if task_ids is None:
            task_ids = list(self._tasks.keys())
        
        logger.info(f"开始批量下载，共 {len(task_ids)} 个任务")
        print(f"[DEBUG] download_all 被调用，任务列表: {task_ids}")
        
        if not task_ids:
            return []
            
        tasks = [self.download(task_id) for task_id in task_ids]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 处理异常结果
        processed_results = []
        for i, result in enumerate(results):
            task_id = task_ids[i]
            if isinstance(result, Exception):
                processed_results.append(DownloadResult(
                    task_id=task_id,
                    success=False,
                    filepath=None,
                    error_message=str(result)
                ))
            else:
                processed_results.append(result)
                
        return processed_results
        
    def get_task_status(self, task_id: str) -> Optional[DownloadStatus]:
        """获取任务状态"""
        task = self._tasks.get(task_id)
        return task.status if task else None
        
    def get_task_progress(self, task_id: str) -> float:
        """获取任务进度"""
        task = self._tasks.get(task_id)
        return task.progress if task else 0.0
        
    def get_all_progress(self) -> Tuple[int, int, float]:
        """
        获取总体下载进度
        
        Returns:
            (已完成任务数, 总任务数, 总体进度百分比)
        """
        total_tasks = len(self._tasks)
        if total_tasks == 0:
            return 0, 0, 0.0
            
        completed = sum(
            1 for task in self._tasks.values()
            if task.status == DownloadStatus.COMPLETED
        )
        
        # 进度基于任务数计算，避免文件大小不同时进度条跳动
        overall_progress = completed / total_tasks if total_tasks > 0 else 0.0
        
        return completed, total_tasks, overall_progress
        
    def remove_task(self, task_id: str, delete_file: bool = False):
        """
        移除下载任务
        
        Args:
            task_id: 任务 ID
            delete_file: 是否删除已下载的文件
        """
        task = self._tasks.pop(task_id, None)
        
        if task and delete_file and task.filepath.exists():
            task.filepath.unlink()
            logger.info(f"已删除文件: {task.filepath}")
            
    def clear_completed(self, delete_failed: bool = False):
        """清理已完成的任务"""
        to_remove = [
            task_id for task_id, task in self._tasks.items()
            if task.status == DownloadStatus.COMPLETED
            or (delete_failed and task.status == DownloadStatus.FAILED)
        ]
        
        for task_id in to_remove:
            self._tasks.pop(task_id, None)


# 便捷函数
async def download_video(
    url: str,
    output_path: str,
    filename: Optional[str] = None,
    proxy: Optional[str] = None,
    on_progress: Optional[Callable[[int, int, float], None]] = None
) -> DownloadResult:
    """
    便捷函数：下载单个视频
    
    示例:
        result = await download_video(
            "https://example.com/video.mp4",
            "./downloads",
            "my_video"
        )
    """
    async with AsyncDownloader(output_path, proxy=proxy) as downloader:
        if on_progress:
            downloader.on_progress = lambda tid, cur, total, prog: on_progress(cur, total, prog)
            
        task = downloader.add_task("single", url, filename)
        return await downloader.download("single")


async def download_videos(
    urls: List[Tuple[str, str]],  # (url, filename) 列表
    output_path: str,
    concurrency: int = 5,
    proxy: Optional[str] = None,
    on_progress: Optional[Callable[[str, int, int, float], None]] = None,
    on_complete: Optional[Callable[[DownloadResult], None]] = None
) -> List[DownloadResult]:
    """
    便捷函数：批量下载视频
    
    示例:
        urls = [
            ("https://example.com/1.mp4", "video1"),
            ("https://example.com/2.mp4", "video2"),
        ]
        results = await download_videos(urls, "./downloads")
    """
    async with AsyncDownloader(output_path, concurrency=concurrency, proxy=proxy) as downloader:
        downloader.on_progress = on_progress
        downloader.on_complete = on_complete
        
        for i, (url, filename) in enumerate(urls):
            downloader.add_task(f"task_{i}", url, filename)
            
        return await downloader.download_all()
