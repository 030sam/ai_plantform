# MySQL 引導設定（Windows）

> 你的本機已安裝 MySQL，但還沒有為本專案建立專用資料庫與帳號。這份文件帶你一步步做。
> **安全規則**：你的 root 密碼與新帳號密碼，**不要貼給 AI**，也不要寫進任何會進版控的檔案。回報結果時請把密碼遮成 `****`。
> AI 角色：【BE 小料】負責引導；你負責在自己的電腦上執行與回報。

## 我們要建立什麼

|項目|名稱|用途|
|-|-|-|
|正式資料庫|`ai_platform`|你實際使用的對話、金鑰、用量|
|測試資料庫|`ai_platform_test`|自動化測試專用，**可被清空重建**|
|專用帳號|`ai_platform`（僅限 localhost）|本專案唯一使用的帳號，不使用 root|

> 為什麼要兩個資料庫：自動化測試會大量建立與刪除資料。分開後，AI 開發與測試時**碰不到你的真實 Key 與對話**。程式會在啟動測試時檢查資料庫名稱必須以 `_test` 結尾，否則直接拒絕執行。

\---

## 步驟 1：確認 MySQL 服務有在跑

1. 按 `Win + R`，輸入 `services.msc`，按 Enter。
2. 找名稱像 `MySQL80`（或 `MySQL`、`MySQL84`）的服務，狀態應為「執行中」。
3. 若不是，對它按右鍵 → 啟動。

或者在命令提示字元執行（把 `MySQL80` 換成你看到的名稱）：

```
sc query MySQL80
```

看到 `STATE : 4 RUNNING` 就是正常。

**請回報**：服務名稱與狀態。

## 步驟 2：用 root 登入 MySQL

任選其一：

* **方式 A（最簡單）**：開始功能表搜尋「MySQL 8.0 Command Line Client」，開啟後輸入 root 密碼。
* **方式 B**：命令提示字元執行下面指令（路徑依你的安裝位置調整，版本資料夾名稱可能不同）：

```
"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p
```

看到 `mysql>` 提示符號就成功了。

> 若出現「找不到指令」或路徑不存在，請回報 MySQL 的實際安裝資料夾（可在開始功能表對 MySQL 捷徑按右鍵 → 開啟檔案位置查看）。

## 步驟 3：建立資料庫與帳號

在 `mysql>` 後**逐段貼上並按 Enter**。把 `請換成你自己的強密碼` 改成你自己想的密碼。

**密碼建議**：16 字元以上，只用英文字母與數字（避免使用 `@ : / # ? %`，這些字元放進連線字串容易出錯）。

```sql
CREATE DATABASE ai_platform
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE DATABASE ai_platform_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER 'ai_platform'@'localhost' IDENTIFIED BY '請換成你自己的強密碼';

GRANT ALL PRIVILEGES ON ai_platform.*      TO 'ai_platform'@'localhost';
GRANT ALL PRIVILEGES ON ai_platform_test.* TO 'ai_platform'@'localhost';

FLUSH PRIVILEGES;
```

> 若你的 MySQL 不是 8.x（不支援 `utf8mb4_0900_ai_ci`），把定序改成 `utf8mb4_unicode_ci`。

然後確認建立成功：

```sql
SHOW DATABASES LIKE 'ai_platform%';
SELECT user, host FROM mysql.user WHERE user = 'ai_platform';
```

應該看到兩個資料庫與一個帳號。輸入 `exit` 離開。

**請回報**：兩個查詢結果是否都有出現（不用貼密碼）。

## 步驟 4：用新帳號測試登入

在命令提示字元執行（路徑依你的安裝位置）：

```
"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u ai_platform -p ai_platform
```

輸入你剛設定的密碼，看到 `mysql>` 後執行：

```sql
SELECT 1;
SHOW VARIABLES LIKE 'character_set_server';
SELECT VERSION();
```

**請回報**：`SELECT VERSION();` 的結果（用來填 Q23）。

> 你已回報版本為 **26.10**：這是 Oracle 新的「年.月」版本格式的 Innovation 版，`VERSION()` 仍會顯示三段式（如 `26.10.0`），本文件的語法皆適用。

## 步驟 5：把連線資訊放進 `.env`

專案根目錄的 `.env`（**不會進版控**）加入：

```
DATABASE_URL=mysql+aiomysql://ai_platform:你的密碼@127.0.0.1:3306/ai_platform?charset=utf8mb4
TEST_DATABASE_URL=mysql+aiomysql://ai_platform:你的密碼@127.0.0.1:3306/ai_platform_test?charset=utf8mb4
```

> 使用 `127.0.0.1` 而不是 `localhost`，可避免在部分 Windows 環境下的名稱解析差異。
> 若 `.env` 還不存在，`start.bat` 第一次執行時會依 `.env.example` 幫你建立並提示你填寫（見 `windows-launcher-spec.md`）。

## 步驟 6：之後 `start.bat` 會替你檢查什麼

* MySQL 連得上、帳號與資料庫存在。
* 字元集為 `utf8mb4`。
* 若連不上，會用白話告訴你卡在哪一步，並指回本文件對應步驟。

\---

## 常見問題

|症狀|可能原因與處理|
|-|-|
|`Access denied for user`|密碼打錯，或帳號是 `'ai_platform'@'localhost'` 但你用不同主機連線；重做步驟 3 的 `CREATE USER`／改用 `ALTER USER 'ai_platform'@'localhost' IDENTIFIED BY '新密碼';`|
|`Can't connect to MySQL server`|服務沒啟動（步驟 1），或埠號不是 3306（在 `my.ini` 或安裝時可能改過，請回報）|
|`'mysql' 不是內部或外部命令`|`mysql.exe` 不在 PATH，使用完整路徑（如上）即可；不需要改 PATH|
|程式連線時出現與 `caching_sha2_password` 相關的錯誤|MySQL 8 預設驗證方式需要 `cryptography` 套件；本專案本來就會安裝，若遇到請回報完整訊息|
|密碼含特殊字元導致連線字串錯誤|改用只含英數的密碼，或由後端用 `URL.create()` 組連線（BE 小料處理）|

## 備份用帳號憑證檔（P1-19 時再做）

之後備份腳本會需要一個放在**專案外**的憑證檔（例如 `C:\Users\你\.ai_platform_backup.cnf`），格式如下，並限制只有你的帳號可讀。**現在不用做**，P1-19 時會再引導：

```
[client]
user=ai_platform
password=你的密碼
```

