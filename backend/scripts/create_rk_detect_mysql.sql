-- 在 RK3588 板子本机 MySQL 执行一次（与 GPU 的 heiyan_detect 隔离）。
-- 用法示例：
--   mysql -uroot -pxx7x1234 < scripts/create_rk_detect_mysql.sql

CREATE DATABASE IF NOT EXISTS rk_detect
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- 若使用 root@localhost 已存在，只需保证密码为 xx7x1234，并可连本库即可。
-- 如需允许局域网其它机器访问（一般不推荐 root 远程），可按需：
-- CREATE USER IF NOT EXISTS 'root'@'192.168.40.%' IDENTIFIED BY 'xx7x1234';
-- GRANT ALL PRIVILEGES ON rk_detect.* TO 'root'@'192.168.40.%';
-- FLUSH PRIVILEGES;

-- 验证：
-- SHOW DATABASES LIKE 'rk_detect';
