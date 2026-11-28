"""日志配置模块 - 统一日志管理

配置日志格式、输出目标（控制台 + 文件）、日志级别等。
支持按天滚动日志文件，避免单个日志文件过大。
"""
import os
import logging
from logging.handlers import TimedRotatingFileHandler

# 日志目录：backend/logs（本文件在 conf/ 下）
LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs')
os.makedirs(LOG_DIR, exist_ok=True)

# 日志格式
LOG_FORMAT = '%(asctime)s [%(levelname)s] %(name)s: %(message)s'
LOG_DATE_FORMAT = '%Y-%m-%d %H:%M:%S'

# 日志级别映射
LEVEL_MAP = {
    'DEBUG': logging.DEBUG,
    'INFO': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
    'CRITICAL': logging.CRITICAL,
}


def setup_logger(name='black_smoke', level='INFO', log_file=None):
    """配置并返回 logger 实例

    Args:
        name: logger 名称
        level: 日志级别 ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')
        log_file: 日志文件名（不含路径），默认使用 name.log

    Returns:
        logging.Logger 实例
    """
    logger = logging.getLogger(name)

    # 避免重复添加 handler
    if logger.handlers:
        return logger

    # 设置日志级别
    log_level = LEVEL_MAP.get(level.upper(), logging.INFO)
    logger.setLevel(log_level)

    # 创建 formatter
    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)

    # 控制台 handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 文件 handler（按天滚动）
    if log_file is None:
        log_file = f'{name}.log'

    log_path = os.path.join(LOG_DIR, log_file)
    file_handler = TimedRotatingFileHandler(
        log_path,
        when='midnight',
        interval=1,
        backupCount=30,  # 保留 30 天日志
        encoding='utf-8'
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def get_logger(name=None):
    """获取已配置的 logger，如果未配置则返回默认 logger

    Args:
        name: logger 名称，默认使用 'black_smoke'

    Returns:
        logging.Logger 实例
    """
    if name is None:
        name = 'black_smoke'

    logger = logging.getLogger(name)

    # 如果 logger 没有 handler，使用默认配置
    if not logger.handlers:
        # 检查根 logger 是否有 handler
        if not logging.root.handlers:
            # 使用默认配置
            return setup_logger(name)
        else:
            # 使用根 logger 的配置
            return logger

    return logger


# 创建默认 logger
default_logger = setup_logger('black_smoke', 'INFO')


def print_info(message, *args):
    """替代 print 的便捷函数 - INFO 级别"""
    default_logger.info(message, *args)


def print_warning(message, *args):
    """替代 print 的便捷函数 - WARNING 级别"""
    default_logger.warning(message, *args)


def print_error(message, *args):
    """替代 print 的便捷函数 - ERROR 级别"""
    default_logger.error(message, *args)


def print_debug(message, *args):
    """替代 print 的便捷函数 - DEBUG 级别"""
    default_logger.debug(message, *args)
