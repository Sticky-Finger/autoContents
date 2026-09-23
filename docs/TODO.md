# TODO

- [x] 重构 `pdf_metadata_extractor.py`：把目录定位从"滑动窗口+选最长段"改成"顺序扫描 2 页窗口 + 早停"，LLM 调用从 50+ 降到 ≤10。详见 [plan/20260924-020317-toc-scan-simplify.md](plan/20260924-020317-toc-scan-simplify.md)
  - 已实现并提交（commit `874081c`）
  - 同步把 `content_start` 改为 `toc_end + 1`（去除有噪声的 LLM-based `calculate_offset`）
  - 在 `应用随机过程.pdf` 上验证：`toc_start=7, toc_end=8, content_start=9`，5 次 LLM 调用

可选跟进：

- [ ] 删除已不再调用的 `calculate_offset` 函数（`pdf_metadata_extractor.py:420-?`）