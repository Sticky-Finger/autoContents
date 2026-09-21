"""跑完整流水线：拿最新的 final json + 生成带书签的 PDF"""
import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from mainprogress.pipeline import process_pdf
from pathlib import Path

src = Path(r'C:\Users\wpw\Downloads\现代数值计算.pdf')
work_root = Path('data/_diag_session')

result = process_pdf(src, work_root=work_root, timeout=900)
print('ok =', result.ok)
print('error =', result.error)
print('book_name =', result.book_name)
print('output_pdf =', result.output_pdf)
print('session_id =', result.session_id)
print('base_dir =', result.base_dir)
print('--- failed_step =', result.failed_step)
