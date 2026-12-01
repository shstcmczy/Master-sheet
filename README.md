# Master-sheet
Materials Sourcing

## 报价目录 COA

在报价明细上点击对应行的「添加 COA」，登录拥有仓库写入权限的 GitHub 账号。上传页会定位到该报价目录。将批号写入唯一文件名，如 `LOT-2026-1201.pdf`，提交到 `main`。以后可继续向同一目录添加其他批次。

提交后由现有 GitHub Pages 流程发布。部署完成后刷新报价页，点击文件名查看 COA。支持 PDF、PNG、JPEG、WebP、GIF、AVIF、BMP 和 TIFF。仓库和文件均公开。

## 更新 Materials Master

先同步仓库 `main`，从当前发布版本运行以下命令。需要 Python 3.10 及以上和 `openpyxl>=3.1,<4`。

```sh
python3 tools/update_catalogue.py /path/to/Materials_Master_YYYY-MM-DD.xlsx
```

文件名不含日期时，传入 `--version YYYY-MM-DD`。工具保留原始 Excel 字节，按原料编号、供应商和报价内容匹配已有标识，价格和排序不参与标识匹配。保留 `coa/` 目录和 `coa/quotes.json`，提交新版 `index.html` 及新增报价对应的目录和登记记录。

供应商改名、规格更改或相近报价无法确认时，工具会提示需要核对的已有附件标识。确认仍是同一报价后使用 `--pin COA_ID=MATERIAL_ID:ROW`，其中 `ROW` 是新报价明细中的数据行序号，从 1 开始。确认报价已撤下时使用 `--retire COA_ID`，历史文件继续保存在原目录。
