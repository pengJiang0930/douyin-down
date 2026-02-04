"""
下载记录管理模块
用于记录已下载的作品ID，避免重复下载
"""

import json
import os
from pathlib import Path
from typing import Set, Dict, List, Optional
from datetime import datetime
from dataclasses import dataclass, asdict
from loguru import logger


@dataclass
class DownloadedWork:
    """已下载作品记录"""
    aweme_id: str
    author_name: str
    work_type: str  # "video" 或 "image"
    file_count: int  # 文件数量（视频为1，图片为图片数量）
    download_time: str
    file_paths: List[str]  # 文件路径列表


class DownloadRecordManager:
    """
    下载记录管理器
    
    功能：
    1. 记录已下载的作品ID
    2. 检查作品是否已下载
    3. 按作者分类管理下载记录
    """
    
    def __init__(self, record_dir: str = "./downloads/.records"):
        self.record_dir = Path(record_dir)
        self.record_dir.mkdir(parents=True, exist_ok=True)
        self._cache: Dict[str, Set[str]] = {}  # 缓存：author -> set(aweme_ids)
        
    def _get_record_file(self, author_name: str) -> Path:
        """获取作者的记录文件路径"""
        # 清理作者名中的非法字符
        safe_name = "".join(c for c in author_name if c.isalnum() or c in (' ', '-', '_')).strip()
        return self.record_dir / f"{safe_name}_record.json"
    
    def _load_record(self, author_name: str) -> Dict[str, dict]:
        """加载作者的下载记录"""
        if author_name in self._cache:
            return {id_: {} for id_ in self._cache[author_name]}
            
        record_file = self._get_record_file(author_name)
        if not record_file.exists():
            return {}
        
        try:
            with open(record_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # 更新缓存
                self._cache[author_name] = set(data.keys())
                return data
        except Exception as e:
            logger.error(f"加载下载记录失败: {e}")
            return {}
    
    def _save_record(self, author_name: str, records: Dict[str, dict]):
        """保存作者的下载记录"""
        record_file = self._get_record_file(author_name)
        try:
            with open(record_file, 'w', encoding='utf-8') as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
            # 更新缓存
            self._cache[author_name] = set(records.keys())
        except Exception as e:
            logger.error(f"保存下载记录失败: {e}")
    
    def is_downloaded(self, author_name: str, aweme_id: str) -> bool:
        """
        检查作品是否已下载
        
        Args:
            author_name: 作者名
            aweme_id: 作品ID
            
        Returns:
            是否已下载
        """
        # 先检查缓存
        if author_name in self._cache:
            return aweme_id in self._cache[author_name]
        
        # 加载记录
        records = self._load_record(author_name)
        return aweme_id in records
    
    def add_record(
        self,
        author_name: str,
        aweme_id: str,
        work_type: str = "video",
        file_count: int = 1,
        file_paths: List[str] = None,
        user_url: str = None
    ):
        """
        添加下载记录

        Args:
            author_name: 作者名
            aweme_id: 作品ID
            work_type: 作品类型
            file_count: 文件数量
            file_paths: 文件路径列表
            user_url: 用户主页URL
        """
        records = self._load_record(author_name)

        # 获取现有的user_url（如果有）
        existing_url = None
        if records:
            for record in records.values():
                if isinstance(record, dict) and "user_url" in record:
                    existing_url = record["user_url"]
                    break

        records[aweme_id] = {
            "aweme_id": aweme_id,
            "author_name": author_name,
            "work_type": work_type,
            "file_count": file_count,
            "download_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "file_paths": file_paths or [],
            "user_url": user_url or existing_url
        }

        self._save_record(author_name, records)
        logger.debug(f"添加下载记录: {author_name} - {aweme_id}")

    def get_user_url(self, author_name: str) -> Optional[str]:
        """获取用户的URL"""
        records = self._load_record(author_name)
        for record in records.values():
            if isinstance(record, dict) and "user_url" in record:
                return record["user_url"]
        return None
    
    def remove_record(self, author_name: str, aweme_id: str):
        """移除下载记录"""
        records = self._load_record(author_name)
        if aweme_id in records:
            del records[aweme_id]
            self._save_record(author_name, records)
            logger.debug(f"移除下载记录: {author_name} - {aweme_id}")
    
    def get_downloaded_ids(self, author_name: str) -> Set[str]:
        """获取作者的所有已下载作品ID"""
        records = self._load_record(author_name)
        return set(records.keys())
    
    def get_record_info(self, author_name: str, aweme_id: str) -> Optional[dict]:
        """获取指定作品的下载记录"""
        records = self._load_record(author_name)
        return records.get(aweme_id)
    
    def clear_records(self, author_name: str):
        """清空作者的下载记录"""
        record_file = self._get_record_file(author_name)
        if record_file.exists():
            record_file.unlink()
        if author_name in self._cache:
            del self._cache[author_name]
        logger.info(f"清空下载记录: {author_name}")


# 全局实例
download_record_manager = DownloadRecordManager()
