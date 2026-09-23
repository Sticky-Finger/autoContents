# TODO

可选进行中：

- [ ] 重构 `pdf_metadata_extractor.py`：把目录定位从"滑动窗口+选最长段"改成"顺序扫描 2 页窗口 + 早停"，LLM 调用从 50+ 降到 ≤10。详见 [plan/20260924-020317-toc-scan-simplify.md](plan/20260924-020317-toc-scan-simplify.md)