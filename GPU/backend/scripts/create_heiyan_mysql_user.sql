-- 用 root 在 Navicat / mysql 客户端执行一次。
-- 作用：为黑烟系统创建专用账号，仅可访问 heiyan_detect。

CREATE DATABASE IF NOT EXISTS heiyan_detect
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- 按需修改密码
CREATE USER IF NOT EXISTS 'heiyan_app'@'%' IDENTIFIED BY '请改成强密码';
CREATE USER IF NOT EXISTS 'heiyan_app'@'localhost' IDENTIFIED BY '请改成强密码';
CREATE USER IF NOT EXISTS 'heiyan_app'@'192.168.40.%' IDENTIFIED BY '请改成强密码';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER
  ON heiyan_detect.* TO 'heiyan_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER
  ON heiyan_detect.* TO 'heiyan_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, ALTER
  ON heiyan_detect.* TO 'heiyan_app'@'192.168.40.%';

FLUSH PRIVILEGES;

-- 验证：
-- SHOW GRANTS FOR 'heiyan_app'@'%';
