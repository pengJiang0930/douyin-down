"""
配置管理模块
负责保存和加载用户配置，包括下载路径、代理设置、Cookie等
"""

import json
import os
from pathlib import Path
from typing import Dict, Optional, Any
from dataclasses import dataclass, asdict
from loguru import logger


@dataclass
class AppConfig:
    """应用配置数据类"""
    download_path: str = "./downloads"
    proxy: str = ""
    cookie: str = ""  # Cookie 字符串
    concurrency: int = 5
    headless: bool = True
    separate_image_folder: bool = False  # 图片作品是否单独保存到文件夹
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'AppConfig':
        """从字典创建配置对象"""
        return cls(**data)


class ConfigManager:
    """
    配置管理器
    
    功能：
    1. 加载和保存配置到 JSON 文件
    2. 管理配置文件的存储路径
    3. 提供默认配置
    """
    
    def __init__(self, config_dir: Optional[str] = None):
        """
        初始化配置管理器
        
        Args:
            config_dir: 配置目录，默认为用户主目录下的 .dy-down
        """
        if config_dir:
            self.config_dir = Path(config_dir)
        else:
            # 使用用户主目录下的 .dy-down
            self.config_dir = Path.home() / ".dy-down"
        
        self.config_file = self.config_dir / "config.json"
        self._config: Optional[AppConfig] = None
        
        # 确保配置目录存在
        self._ensure_config_dir()
    
    def _ensure_config_dir(self):
        """确保配置目录存在"""
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"配置目录: {self.config_dir}")
        except Exception as e:
            logger.error(f"创建配置目录失败: {e}")
            # 回退到当前目录
            self.config_dir = Path("./config")
            self.config_dir.mkdir(parents=True, exist_ok=True)
            self.config_file = self.config_dir / "config.json"
    
    def load(self) -> AppConfig:
        """
        加载配置
        
        Returns:
            配置对象
        """
        if self._config is not None:
            return self._config
        
        if not self.config_file.exists():
            logger.info("配置文件不存在，使用默认配置")
            self._config = AppConfig()
            self.save()  # 创建默认配置文件
            return self._config
        
        try:
            with open(self.config_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            self._config = AppConfig.from_dict(data)
            logger.info("配置加载成功")
            return self._config
            
        except Exception as e:
            logger.error(f"加载配置失败: {e}，使用默认配置")
            self._config = AppConfig()
            return self._config
    
    def save(self, config: Optional[AppConfig] = None):
        """
        保存配置
        
        Args:
            config: 要保存的配置对象，None 则保存当前配置
        """
        if config is not None:
            self._config = config
        
        if self._config is None:
            self._config = AppConfig()
        
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self._config.to_dict(), f, ensure_ascii=False, indent=2)
            logger.info(f"配置已保存到: {self.config_file}")
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
    
    def get(self) -> AppConfig:
        """获取当前配置（自动加载）"""
        if self._config is None:
            return self.load()
        return self._config
    
    def update(self, **kwargs):
        """
        更新配置
        
        Args:
            **kwargs: 要更新的配置项
        """
        config = self.get()
        for key, value in kwargs.items():
            if hasattr(config, key):
                setattr(config, key, value)
                logger.debug(f"配置更新: {key} = {value}")
        
        self.save(config)
    
    def clear_cookie(self):
        """清除 Cookie"""
        self.update(cookie="")
        logger.info("Cookie 已清除")
    
    def get_cookie_masked(self) -> str:
        """获取脱敏后的 Cookie（用于显示）"""
        cookie = self.get().cookie
        if not cookie:
            return ""
        
        # 只显示前20个字符
        if len(cookie) > 20:
            return cookie[:20] + "..."
        return cookie


# 便捷函数
def parse_cookie_string(cookie_str: str) -> list:
    """
    解析 Cookie 字符串为 Playwright 格式
    
    Args:
        cookie_str: Cookie 字符串，如 "name1=value1; name2=value2"
        
    Returns:
        Playwright 格式的 Cookie 列表
    """
    cookies = []
    
    if not cookie_str:
        return cookies
    
    # 处理 JSON 格式
    if cookie_str.strip().startswith('[') or cookie_str.strip().startswith('{'):
        try:
            data = json.loads(cookie_str)
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                # 转换为 Playwright 格式
                for name, value in data.items():
                    if isinstance(value, str):
                        cookies.append({
                            "name": name,
                            "value": value,
                            "domain": ".douyin.com",
                            "path": "/"
                        })
                return cookies
        except json.JSONDecodeError:
            pass  # 不是 JSON，继续按字符串处理
    
    # 处理标准 Cookie 字符串格式
    pairs = cookie_str.split(';')
    
    for pair in pairs:
        pair = pair.strip()
        if not pair:
            continue
        
        if '=' in pair:
            name, value = pair.split('=', 1)
            name = name.strip()
            value = value.strip()
            
            # 跳过空值
            if not name:
                continue
            
            cookies.append({
                "name": name,
                "value": value,
                "domain": ".douyin.com",
                "path": "/"
            })
    
    return cookies


# 全局配置管理器实例
_config_manager: Optional[ConfigManager] = None


def get_config_manager() -> ConfigManager:
    """获取全局配置管理器实例"""
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager


def get_config() -> AppConfig:
    """获取当前配置"""
    return get_config_manager().get()
