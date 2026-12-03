# Master-sheet
Materials Sourcing

## 报价目录 COA

在报价明细上点击对应供应商的「添加 COA」，登录拥有仓库写入权限的 GitHub 账号。同一原料下，该供应商的所有 MOQ 共用一个上传目录。将批号写入唯一文件名，如 `LOT-2026-1201.pdf`，提交到 `main`。以后可继续向同一目录添加其他批次。已有报价目录中的 COA 会集中显示在对应供应商的 COA 栏。

提交后由现有 GitHub Pages 流程发布。部署完成后刷新报价页，点击文件名打开或下载 COA。支持 PDF、Word（.doc、.docx）、PNG、JPEG、WebP、GIF、AVIF、BMP 和 TIFF。仓库和文件均公开。

## 更新 Materials Master

先同步仓库 `main`，从当前发布版本运行以下命令。需要 Python 3.10 及以上和 `openpyxl>=3.1,<4`。

```sh
python3 tools/update_catalogue.py /path/to/Materials_Master_YYYY-MM-DD.xlsx
```

文件名不含日期时，传入 `--version YYYY-MM-DD`。工具保留原始 Excel 字节，并按原料编号及供应商名称匹配已有 COA 标识。保留 `coa/` 目录和 `coa/quotes.json`，提交新版 `index.html` 及新增供应商对应的目录和登记记录。

供应商改名且无法自动匹配时，工具会提示需要核对的已有 COA 标识。确认仍是同一供应商后使用 `--pin COA_ID=MATERIAL_ID:ROW`，其中 `ROW` 是新报价明细中的数据行序号，从 1 开始。确认该供应商在此原料下已撤下时使用 `--retire COA_ID`，历史文件继续保存在原目录。
