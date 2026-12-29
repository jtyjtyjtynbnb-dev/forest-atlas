# 可选 MySQL 存储与数据迁移

Forest Atlas 默认使用 SQLite（`~/.forest-atlas/atlas.sqlite3`），不需要安装任何数据库。MySQL 是可选后端，适合多人共享同一份分析数据，或需要用 DBeaver 等工具直接查看表。

## 1. 安装依赖

```powershell
py -m pip install -e ".[mysql]"
```

未安装时选择 MySQL 地址会得到 `mysql_driver_missing` 提示，界面会回退到默认 SQLite。

## 2. 建库并指定连接

```sql
CREATE DATABASE IF NOT EXISTS forest_atlas CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

```powershell
$env:FOREST_ATLAS_DATABASE_URL = "mysql+pymysql://forest_atlas:your-password@127.0.0.1:3306/forest_atlas"
```

首次连接时应用会自动建表；也可以在 DBeaver 里手动执行 `forest_atlas/adapters/mysql_schema.sql`。界面和错误信息只显示 `MySQL · host/db`，不会显示密码。密码只通过环境变量传入，不要写进仓库。

## 3. 在后端之间迁移

`forest-atlas-migrate` 在任意两个后端之间复制全部数据（项目、分析历史、快照、备注、映射决策、工作区）：

```powershell
# 默认 SQLite → MySQL
forest-atlas-migrate --from sqlite --to "mysql+pymysql://forest_atlas:your-password@127.0.0.1:3306/forest_atlas"

# 指定 SQLite 文件 → MySQL，覆盖目标中已存在的同主键记录
forest-atlas-migrate --from "sqlite:///C:/Users/you/.forest-atlas/atlas.sqlite3" --to "mysql+pymysql://..." --replace
```

默认跳过目标中已存在的主键，可以重复执行；加 `--replace` 则覆盖。

## 4. 备份

- SQLite：界面"导出"页或 `forest-atlas backup <文件>`，使用 SQLite 在线备份 API，运行中也能安全备份。
- MySQL：请使用 `mysqldump`，应用内备份会提示不支持。

## 5. MySQL 集成测试

MySQL 测试默认跳过。准备一个空的测试库后：

```powershell
$env:FOREST_ATLAS_TEST_DATABASE_URL = "mysql+pymysql://user:pass@127.0.0.1:3306/forest_atlas_test"
py -m pytest -q tests/test_repository.py
```

测试会清空该库中的项目数据，不要指向正式库。
