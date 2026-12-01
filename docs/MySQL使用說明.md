# MySQL 使用說明

本項目的字典和離線檢索均可直接使用 `KuangxGhyueenq.json`。需要用 SQL 查字、按反切檢索或統計聲韻時，才需執行 [MySQL 匯入腳本](../scripts/runMySQL.py)。

## 數據來源

匯入腳本讀取同一次生成的五個文件，寫入 `kuangxghyueenq` 數據庫的三張表。

| 表名 | 來源文件 | 內容 |
| --- | --- | --- |
| `KuangxYonh` | `resource/coproducts/KuangxYonh_info.json` | 每個字音一條記錄，含字頭、反切、釋義及聲韻母編號。多音字可佔多條。 |
| `sjengmux` | `output/sjeng.json` | 每個聲母編號對應的聲母名、國際音標和拼音。 |
| `yonhmiuk` | `output/yonh.json`、`output/yonh_IPA.json`、`output/yonh_Alphabet.json` | 每個韻母編號對應的韻目、等呼、聲調、國際音標和拼音。 |

修改擬音或修訂規則後，先在項目根目錄執行 `python scripts/run.py` 生成字典。已有同一版本的五個文件時，可直接匯入。單獨替換根目錄的總合 JSON 不會更新這五個文件。

## 匯入與更新

1. 首次使用，先在 MySQL 中建立數據庫。使用 `utf8mb4` 才能完整保存「𥱻」等字。

   ```sql
   CREATE DATABASE IF NOT EXISTS kuangxghyueenq CHARACTER SET utf8mb4;
   ```

2. 在項目根目錄執行下列命令。`PyMySQL` 只需在使用的 Python 環境安裝一次。

   ```sh
   python -m pip install PyMySQL
   python scripts/runMySQL.py
   ```

3. 依次輸入主機、用戶名和密碼。主機留空取 `localhost`，用戶名留空取 `root`。也可使用對該庫有建表、調整表結構和讀寫權限的其他帳戶。

腳本會建立所需的表，並按主鍵逐條比對。新增、修改的字條會寫入，本次生成檔已無的記錄會從這三張表中移除。因此，另行撰寫的校記宜存入獨立的表。三表的數據更新一併提交，出錯時一併回滾。首次建表、擴充舊版欄寬等結構調整在這一步之前完成。

每次執行後，終端會列出各表的總筆數及新增、更新、移除數。以相同文件再次匯入，且庫內數據未變時，三項改動數均爲零。`KuangxYonh.ID` 按當次生成檔的字條順序從 1 編定，重排小韻後，同一個 `ID` 可能指向別的字條。

## 查字示例

在 MySQL 中選定數據庫，再以大小寫有別的聲、韻母編號連接三表。下例列出「攤」的全部字音，可按反切和釋義辨認所查的一讀。

```sql
USE kuangxghyueenq;

SELECT k.`CHAR` AS 字頭, k.PYANXCHET AS 反切,
       s.SJENGMUX AS 聲母, y.YONHMIUK AS 韻母,
       CONCAT(s.SJENGMUX_IPA, y.YONHMIUK_IPA) AS 擬音,
       k.MEANING AS 釋義
FROM KuangxYonh AS k
JOIN sjengmux AS s ON s.SJENGMUX_symbol = k.SJENGMUX_symbol
JOIN yonhmiuk AS y ON y.YONHMIUK_symbol = k.YONHMIUK_symbol
WHERE k.`CHAR` = '攤'
ORDER BY k.ID;
```
