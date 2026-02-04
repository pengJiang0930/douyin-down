"""
抖音数据解析与处理模块
负责 URL 解析、数据清洗、无水印地址转换等功能
"""

import re
import urllib.parse
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from pathlib import Path
import json


@dataclass
class ParsedUserInfo:
    """解析后的用户信息"""
    sec_user_id: str
    nickname: str = ""
    signature: str = ""
    avatar_url: str = ""
    follower_count: int = 0
    following_count: int = 0
    total_favorited: int = 0
    aweme_count: int = 0


@dataclass
class ParsedVideoInfo:
    """解析后的视频信息（用于导出）"""
    aweme_id: str
    desc: str
    create_time: str  # 格式化后的时间字符串
    author_name: str
    duration: str  # 格式化后的时长
    digg_count: int
    comment_count: int
    share_count: int
    play_count: int
    cover_url: str
    video_url: str
    local_path: str = ""  # 本地保存路径


class URLParser:
    """URL 解析器"""
    
    # 抖音链接匹配模式
    PATTERNS = {
        'user_home': [
            r'douyin\.com/user/([A-Za-z0-9_-]+)',
            r'sec_uid=([A-Za-z0-9_-]+)',
            r'share/user/([A-Za-z0-9_-]+)',
        ],
        'share_link': [
            r'v\.douyin\.com/([A-Za-z0-9_\-]+)',  # 短链接（包含下划线和连字符）
        ],
        'video': [
            r'douyin\.com/video/(\d+)',
            r'modal_id=(\d+)',
        ]
    }
    
    @classmethod
    def extract_sec_user_id(cls, url: str) -> Optional[str]:
        """
        从 URL 中提取 sec_user_id
        
        Args:
            url: 抖音用户链接
            
        Returns:
            sec_user_id 或 None
        """
        for pattern in cls.PATTERNS['user_home']:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return None
    
    @classmethod
    def extract_video_id(cls, url: str) -> Optional[str]:
        """从 URL 中提取视频 ID"""
        for pattern in cls.PATTERNS['video']:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return None
    
    @classmethod
    def is_valid_douyin_url(cls, url: str) -> bool:
        """检查是否为有效的抖音链接"""
        if not url:
            return False
        return any(
            re.search(pattern, url)
            for patterns in cls.PATTERNS.values()
            for pattern in patterns
        )
    
    @classmethod
    def normalize_user_url(cls, url: str) -> Optional[str]:
        """
        标准化用户主页 URL
        
        将各种格式的链接转换为标准格式:
        https://www.douyin.com/user/{sec_user_id}
        """
        sec_user_id = cls.extract_sec_user_id(url)
        if sec_user_id:
            return f"https://www.douyin.com/user/{sec_user_id}"
        return None


class VideoAddressConverter:
    """视频地址转换器"""
    
    @staticmethod
    def remove_watermark(url: str) -> str:
        """
        移除视频水印
        
        策略：
        1. 替换 playwm 为 play
        2. 移除水印相关参数
        """
        if not url:
            return url
            
        # 替换 playwm 为 play
        url = url.replace("playwm", "play")
        
        # 解析 URL
        parsed = urllib.parse.urlparse(url)
        query_params = urllib.parse.parse_qs(parsed.query)
        
        # 移除水印相关参数
        watermark_params = [
            "watermark", "wm", "logo", "is_watermark",
            "is_wm", "watermark_type"
        ]
        for param in watermark_params:
            query_params.pop(param, None)
        
        # 重新构建 URL
        new_query = urllib.parse.urlencode(query_params, doseq=True)
        url = urllib.parse.urlunparse(parsed._replace(query=new_query))
        
        return url
    
    @staticmethod
    def get_highest_quality_url(url_list: List[str]) -> Optional[str]:
        """
        从 URL 列表中选择最高质量的地址
        
        策略：优先选择包含特定标识的 URL
        """
        if not url_list:
            return None
            
        # 优先级顺序
        priority_keywords = ["hd", "1080", "720", "high"]
        
        for keyword in priority_keywords:
            for url in url_list:
                if keyword in url.lower():
                    return url
        
        return url_list[0]


class DataFormatter:
    """数据格式化器"""
    
    @staticmethod
    def format_timestamp(timestamp: int) -> str:
        """将时间戳格式化为可读字符串"""
        try:
            dt = datetime.fromtimestamp(timestamp)
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except:
            return ""
    
    @staticmethod
    def format_duration(seconds: int) -> str:
        """将秒数格式化为时长字符串"""
        if seconds <= 0:
            return "00:00"
        
        minutes = seconds // 60
        secs = seconds % 60
        
        if minutes >= 60:
            hours = minutes // 60
            minutes = minutes % 60
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        
        return f"{minutes:02d}:{secs:02d}"
    
    @staticmethod
    def format_number(num: int) -> str:
        """格式化数字（添加千位分隔符）"""
        if num >= 10000:
            return f"{num / 10000:.1f}万"
        return f"{num:,}"
    
    @staticmethod
    def sanitize_filename(filename: str, max_length: int = 100) -> str:
        """
        清理文件名，移除非法字符
        
        Args:
            filename: 原始文件名
            max_length: 最大长度
            
        Returns:
            清理后的文件名
        """
        # 移除非法字符
        illegal_chars = r'[<>"/\\|?*:]'
        filename = re.sub(illegal_chars, '_', filename)
        
        # 移除控制字符
        filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
        
        # 限制长度
        if len(filename) > max_length:
            filename = filename[:max_length]
        
        # 移除首尾空格和点
        filename = filename.strip('. ')
        
        # 如果为空，使用默认名称
        if not filename:
            filename = "untitled"
            
        return filename


class VideoDataParser:
    """视频数据解析器"""
    
    def __init__(self):
        self.url_parser = URLParser()
        self.address_converter = VideoAddressConverter()
        self.formatter = DataFormatter()
    
    def parse_video_info(self, video_data: Dict) -> ParsedVideoInfo:
        """
        解析视频数据为结构化信息
        
        Args:
            video_data: 原始视频数据字典
            
        Returns:
            解析后的视频信息
        """
        # 基础信息
        aweme_id = video_data.get("aweme_id", "")
        desc = video_data.get("desc", "")
        create_time = video_data.get("create_time", 0)
        
        # 作者信息
        author = video_data.get("author", {})
        author_name = author.get("nickname", "")
        
        # 视频信息
        video = video_data.get("video", {})
        duration = video.get("duration", 0)
        
        # 封面
        cover = video.get("cover", {})
        cover_url_list = cover.get("url_list", [])
        cover_url = cover_url_list[0] if cover_url_list else ""
        
        # 视频地址
        play_addr = video.get("play_addr", {})
        url_list = play_addr.get("url_list", [])
        video_url = ""
        if url_list:
            video_url = self.address_converter.remove_watermark(url_list[0])
        
        # 统计数据
        statistics = video_data.get("statistics", {})
        
        return ParsedVideoInfo(
            aweme_id=aweme_id,
            desc=desc,
            create_time=self.formatter.format_timestamp(create_time),
            author_name=author_name,
            duration=self.formatter.format_duration(duration),
            digg_count=statistics.get("digg_count", 0),
            comment_count=statistics.get("comment_count", 0),
            share_count=statistics.get("share_count", 0),
            play_count=statistics.get("play_count", 0),
            cover_url=cover_url,
            video_url=video_url
        )
    
    def parse_user_info(self, user_data: Dict) -> ParsedUserInfo:
        """解析用户信息"""
        return ParsedUserInfo(
            sec_user_id=user_data.get("sec_uid", ""),
            nickname=user_data.get("nickname", ""),
            signature=user_data.get("signature", ""),
            avatar_url=user_data.get("avatar_thumb", {}).get("url_list", [""])[0],
            follower_count=user_data.get("follower_count", 0),
            following_count=user_data.get("following_count", 0),
            total_favorited=user_data.get("total_favorited", 0),
            aweme_count=user_data.get("aweme_count", 0)
        )
    
    def generate_filename(self, video_info: ParsedVideoInfo, 
                         include_date: bool = True,
                         include_author: bool = True) -> str:
        """
        生成视频文件名
        
        Args:
            video_info: 视频信息
            include_date: 是否包含日期
            include_author: 是否包含作者名
            
        Returns:
            文件名（不含扩展名）
        """
        parts = []
        
        if include_author and video_info.author_name:
            parts.append(video_info.author_name)
            
        if include_date and video_info.create_time:
            date_str = video_info.create_time.split()[0]  # 只取日期部分
            parts.append(date_str)
        
        # 添加描述或 ID
        if video_info.desc:
            desc = self.formatter.sanitize_filename(video_info.desc, 50)
            parts.append(desc)
        else:
            parts.append(video_info.aweme_id)
        
        filename = "_".join(parts)
        return filename


class MetadataExporter:
    """元数据导出器"""
    
    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def export_to_json(self, videos: List[ParsedVideoInfo], 
                       filename: str = "metadata.json") -> Path:
        """导出为 JSON 格式"""
        filepath = self.output_dir / filename
        
        data = [asdict(video) for video in videos]
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        
        return filepath
    
    def export_to_csv(self, videos: List[ParsedVideoInfo],
                      filename: str = "metadata.csv") -> Path:
        """导出为 CSV 格式"""
        import csv
        
        filepath = self.output_dir / filename
        
        if not videos:
            return filepath
        
        fieldnames = [
            "aweme_id", "desc", "create_time", "author_name", 
            "duration", "digg_count", "comment_count", "share_count",
            "play_count", "cover_url", "video_url", "local_path"
        ]
        
        with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for video in videos:
                writer.writerow(asdict(video))
        
        return filepath


# 便捷函数
def parse_douyin_url(url: str) -> Optional[str]:
    """解析抖音链接，返回标准化的用户 URL"""
    return URLParser.normalize_user_url(url)


def convert_to_no_watermark(url: str) -> str:
    """将视频地址转换为无水印版本"""
    return VideoAddressConverter.remove_watermark(url)


def sanitize_filename(name: str) -> str:
    """清理文件名"""
    return DataFormatter.sanitize_filename(name)
